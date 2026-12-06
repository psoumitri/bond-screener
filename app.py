"""Bond screener — a free, standalone Streamlit app.

Four tabs:
  1. Yield curve — US Treasury daily par yield curve (official Treasury XML
     feed, no key), today vs 1 month ago vs 1 year ago, plus the 2s10s spread.
  2. Bond screener — global bonds via TradingView's public bond scanner
     (a direct call to the scanner, no key).
  3. US corporate bonds — the full FINRA TRACE corporate/agency bond list
     (through the `openbb-finra` package, no key), with yield to maturity
     approximated from each bond's last sale price, coupon and maturity.
  4. Convertible bonds — the same FINRA TRACE list filtered to the bonds
     TRACE flags as convertible, with price vs par as a rough moneyness
     proxy. TRACE reports no conversion price, ratio or underlying ticker,
     so this tab cannot show conversion premium, parity or delta.

Data notes (shown in the app too):
  * `tvscreener`, the package this app was originally planned around, was
    discontinued on 30 Nov 2026 after a cease-and-desist from TradingView.
    Its replacement, `tradingview-screener`, then vanished from PyPI in
    Dec 2026, breaking every fresh install — so this tab now calls
    TradingView's scanner directly, with no middleman package.
  * Unauthenticated, TradingView's bond scanner returns only the top 10
    matches (sorted by S&P rating, best first) and ignores server-side
    filters/sorts. All filters in this app are therefore applied in Python
    to the rows returned. That keeps the app honest and fast, but it is
    not a full-universe screen — see the note in the screener tab.
  * The FINRA TRACE list does not report yield to maturity, so the third
    tab computes an APPROXIMATE yield to maturity by solving the bond
    pricing equation from the last sale price, coupon and maturity. It
    assumes no call/put, a clean price and annual coupons, and is only
    computed for fixed-coupon bonds. It is labelled approximate
    throughout the UI. Where TRACE also reports a last-sale yield, the
    two agree to a median of 0.03 percentage points (verified 30 Nov 2026
    on ~32,000 bonds).
  * TRACE does flag convertibles (`isConvertible`): 2,161 in the list
    on 2 Dec 2026, 751 of them fixed-coupon, priced and traded in the
    last year. But it reports no conversion price, conversion ratio or
    underlying ticker, so no conversion premium, parity or delta can be
    computed from this feed — the fourth tab says so plainly and uses
    price vs par as a rough moneyness proxy instead.
  * FRED CSV downloads timed out repeatedly from the test machine, so FRED
    is not used; the Treasury XML feed is the yield-curve source.
"""

import datetime as dt
import io
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
import plotly.express as px
import requests
import streamlit as st

# ---------------------------------------------------------------------------
# Yield curve — US Treasury daily par yield curve (official, no key)
# ---------------------------------------------------------------------------

TREASURY_XML_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/"
    "interest-rates/pages/xml?data=daily_treasury_yield_curve"
    "&field_tdr_date_value_month={yyyymm}"
)
# Yearly archive CSVs — the working fallback now the per-month XML
# endpoint 404s and the TextView HTML table is rendered by JavaScript
# (pd.read_html finds no tables on it, verified 2 Dec 2026).
TREASURY_CSV_ARCHIVE_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/"
    "interest-rates/daily-treasury-rate-archives/"
    "par-yield-curve-rates-{year}.csv"
)

# (label, years) — the tenors plotted, in order.
TENORS = [
    ("1 Mo", 1 / 12),
    ("2 Mo", 2 / 12),
    ("3 Mo", 3 / 12),
    ("6 Mo", 6 / 12),
    ("1 Yr", 1.0),
    ("2 Yr", 2.0),
    ("3 Yr", 3.0),
    ("5 Yr", 5.0),
    ("7 Yr", 7.0),
    ("10 Yr", 10.0),
    ("20 Yr", 20.0),
    ("30 Yr", 30.0),
]
# XML property names from the Treasury feed, in the same order as TENORS.
TREASURY_FIELDS = [
    "BC_1MONTH", "BC_2MONTH", "BC_3MONTH", "BC_6MONTH",
    "BC_1YEAR", "BC_2YEAR", "BC_3YEAR", "BC_5YEAR",
    "BC_7YEAR", "BC_10YEAR", "BC_20YEAR", "BC_30YEAR",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (bond-screener; Streamlit)"}


def _short_err(exc: Exception, limit: int = 200) -> str:
    """One-line error for the UI — never dump a whole page into a banner."""
    return f"{type(exc).__name__}: {str(exc)[:limit]}"


@st.cache_data(ttl=86_400, show_spinner=False)  # 1 day
def fetch_yield_curve_month(year: int, month: int) -> pd.DataFrame:
    """One month of daily par yield curves from the Treasury XML feed.

    Returns a DataFrame indexed by date, one column per tenor label.
    Falls back to the Treasury's yearly archive CSV for the same month
    whenever the XML request or parse fails.
    Raises on failure so the caller can show a friendly error.
    """
    yyyymm = f"{year}{month:02d}"
    url = TREASURY_XML_URL.format(yyyymm=yyyymm)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=45)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
    except Exception:  # noqa: BLE001 — any XML failure falls back to CSV
        # The XML endpoint 404s for recent months (verified 2 Dec 2026),
        # so an HTTP error or unparseable response falls back to the
        # Treasury archive CSV for the same month instead of raising.
        return _fetch_yield_curve_month_csv(yyyymm)
    ns = {
        "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
        "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
    }
    rows = []
    for props in root.findall(".//m:properties", ns):
        def _get(tag: str):
            el = props.find(f"d:{tag}", ns)
            return el.text if el is not None else None

        date = _get("NEW_DATE")
        if not date:
            continue
        vals = {}
        for (label, _), field in zip(TENORS, TREASURY_FIELDS):
            try:
                vals[label] = float(_get(field)) if _get(field) else None
            except (TypeError, ValueError):
                vals[label] = None
        rows.append({"date": pd.to_datetime(date).date(), **vals})
    if rows:
        return pd.DataFrame(rows).set_index("date").sort_index()
    # XML feed returned no entries — the month has no published data yet
    # (happens on the 1st of the month, before the first business day's
    # rates are out). Fall back to the archive CSV for the same month.
    return _fetch_yield_curve_month_csv(yyyymm)


def _fetch_yield_curve_month_csv(yyyymm: str) -> pd.DataFrame:
    """One month of curves from the Treasury's yearly archive CSV.

    Same return shape as the XML path: a DataFrame indexed by date,
    one column per tenor label. Raises if the month has no rows yet
    (so the caller can step back to an earlier month).
    """
    year, month = int(yyyymm[:4]), int(yyyymm[4:])
    url = TREASURY_CSV_ARCHIVE_URL.format(year=year)
    resp = requests.get(url, headers=HEADERS, timeout=45)
    resp.raise_for_status()
    df = pd.read_csv(io.StringIO(resp.text))
    df["Date"] = pd.to_datetime(df["Date"])
    wanted = [label for label, _ in TENORS]
    missing = [c for c in wanted if c not in df.columns]
    if missing:
        raise ValueError(f"Archive CSV lacks tenor columns: {missing}")
    month_df = df[
        (df["Date"].dt.year == year) & (df["Date"].dt.month == month)
    ]
    if month_df.empty:
        raise ValueError(f"No yield-curve data published for {yyyymm} yet")
    month_df = month_df[["Date"] + wanted].copy()
    month_df["Date"] = month_df["Date"].dt.date
    return month_df.set_index("Date").sort_index()


def _curve_on_or_before(curves: pd.DataFrame, target: dt.date) -> pd.Series | None:
    """The curve for `target`, or the latest curve on/before it."""
    past = curves[curves.index <= target]
    return past.iloc[-1] if len(past) else None


def _fetch_month_or_earlier(year: int, month: int) -> pd.DataFrame:
    """The requested month's curves, or the nearest earlier month with data.

    The current month has no data on the 1st (before the first business
    day's rates publish), and "1 month ago" can land two months back on
    the 1st too — so step backwards instead of trusting one month.
    """
    y, m = year, month
    for _ in range(4):
        try:
            return fetch_yield_curve_month(y, m)
        except Exception:  # noqa: BLE001 — try the previous month
            m -= 1
            if m == 0:
                m, y = 12, y - 1
    raise RuntimeError(f"No Treasury yield-curve data near {year}-{month:02d}")


def get_curves() -> tuple[pd.DataFrame, pd.Series, pd.Series | None, pd.Series | None]:
    """Latest curve plus the curves ~1 month and ~1 year earlier.

    Returns (all_recent_rows, latest, one_month_ago, one_year_ago).
    """
    today = dt.date.today()
    one_month = today - dt.timedelta(days=31)
    one_year = today - dt.timedelta(days=365)
    frames = [
        _fetch_month_or_earlier(today.year, today.month),
        _fetch_month_or_earlier(one_month.year, one_month.month),
        _fetch_month_or_earlier(one_year.year, one_year.month),
    ]
    curves = pd.concat(frames).sort_index()
    curves = curves[~curves.index.duplicated(keep="last")]
    latest = curves.iloc[-1]
    return (
        curves,
        latest,
        _curve_on_or_before(curves, one_month),
        _curve_on_or_before(curves, one_year),
    )


# ---------------------------------------------------------------------------
# Bond screener — TradingView public bond scanner, direct call (no library)
# ---------------------------------------------------------------------------

BOND_COLUMNS = [
    "name", "description", "current_coupon", "yield_to_maturity",
    "yield_to_worst", "maturity_date", "years_to_maturity",
    "bond_snp_rating_lt.tr", "bond_moody_rating_lt.tr",
    "bond_fitch_rating_lt.tr", "country", "type", "bond_issuer_type",
]
INVESTMENT_GRADE = {"AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-"}

_TV_SCANNER_URL = "https://scanner.tradingview.com/bond/scan"
_TV_HEADERS = {
    "authority": "scanner.tradingview.com",
    "sec-ch-ua": '" Not A;Brand";v="99", "Chromium";v="98", "Google Chrome";v="98"',
    "accept": "text/plain, */*; q=0.01",
    "content-type": "application/x-www-form-urlencoded; charset=UTF-8",
    "sec-ch-ua-mobile": "?0",
    "user-agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/98.0.4758.102 Safari/537.36"),
    "sec-ch-ua-platform": '"Windows"',
    "origin": "https://www.tradingview.com",
    "sec-fetch-site": "same-site",
    "sec-fetch-mode": "cors",
    "sec-fetch-dest": "empty",
    "referer": "https://www.tradingview.com/",
    "accept-language": "en-US,en;q=0.9,it;q=0.8",
}


def _tv_scan_bonds():
    """POST the bond scan to TradingView's scanner; return (total, frame).

    Direct replacement for the tradingview-screener library's bond()
    preset (same URL, columns, sort and range). The frame has the same
    shape the library returned: an exchange-prefixed 'ticker' column
    plus the requested columns in order.
    """
    payload = {
        "markets": ["bond"],
        "symbols": {},
        "options": {"lang": "en"},
        "columns": BOND_COLUMNS,
        "sort": {"sortBy": "bond_snp_rating_lt", "sortOrder": "desc"},
        "range": [0, 50],
        "ignore_unknown_fields": False,
    }
    resp = requests.post(_TV_SCANNER_URL, json=payload, headers=_TV_HEADERS, timeout=30)
    resp.raise_for_status()
    obj = resp.json()
    columns = ["ticker", *BOND_COLUMNS]
    df = pd.DataFrame(
        ([row["s"], *row["d"]] for row in obj["data"]), columns=columns
    )
    return int(obj["totalCount"]), df


@st.cache_data(ttl=3_600, show_spinner=False)  # 1 hour
def fetch_bonds() -> tuple[pd.DataFrame, int]:
    """Top bonds from TradingView's public bond scanner.

    Returns (dataframe, total_matching_universe). The scanner only
    returns its top 10 rows unauthenticated, sorted by S&P rating —
    see the note in the screener tab. Raises on failure.
    """
    total, df = _tv_scan_bonds()
    if df is None or df.empty:
        return pd.DataFrame(columns=BOND_COLUMNS), int(total or 0)
    df = df.copy()
    # Normalise types for filtering/plotting.
    df["yield_to_maturity"] = pd.to_numeric(df["yield_to_maturity"], errors="coerce")
    df["yield_to_worst"] = pd.to_numeric(df["yield_to_worst"], errors="coerce")
    df["current_coupon"] = pd.to_numeric(df["current_coupon"], errors="coerce")
    df["years_to_maturity"] = pd.to_numeric(df["years_to_maturity"], errors="coerce")
    df["maturity_date"] = pd.to_datetime(
        df["maturity_date"].astype(str), format="%Y%m%d", errors="coerce"
    ).dt.date
    df = df.rename(columns={
        "bond_snp_rating_lt.tr": "S&P rating",
        "bond_moody_rating_lt.tr": "Moody's rating",
        "bond_fitch_rating_lt.tr": "Fitch rating",
        "current_coupon": "Coupon %",
        "yield_to_maturity": "Yield to maturity %",
        "yield_to_worst": "Yield to worst %",
        "years_to_maturity": "Years to maturity",
        "maturity_date": "Maturity date",
        "name": "ISIN / ID",
        "description": "Bond",
        "country": "Country",
        "type": "Type",
        "bond_issuer_type": "Issuer type",
    })
    return df, int(total or 0)


# ---------------------------------------------------------------------------
# US corporate bonds — FINRA TRACE list via openbb-finra (no key)
# ---------------------------------------------------------------------------

# Coupon types for which a yield to maturity can be computed from the
# coupon alone. "Range", "Floating", "Fixed Margin over Index",
# "Fixed then Floating", "Step Up/Step Down" and similar pay coupons
# that move with rates, so no fixed-coupon YTM exists for them.
FINRA_FIXED_COUPON_TYPES = {"Fixed Plain Vanilla", "Fixed Zero Coupon", "Strip"}

# Data-quality guards: TRACE carries some junk rows (e.g. a coupon of
# 248%, a price of 9,970% of par). Yields outside this band are treated
# as bad data and dropped, not displayed.
FINRA_MAX_COUPON_PCT = 25.0
FINRA_YTM_MIN_PCT = -2.0
FINRA_YTM_MAX_PCT = 30.0
FINRA_TRADE_RECENCY_DAYS = 365
# Bump when _clean_finra or the column renames in fetch_finra_bonds
# change: the 1-day cache otherwise keeps serving data cleaned by the
# old code (live, 3 Dec 2026, it served a stats dict without the
# 'convertible' keys and crashed the converts tab).
_FINRA_CACHE_VERSION = 2


def _approx_ytm_pct(price, coupon, years) -> np.ndarray:
    """Approximate yield to maturity, in percent, by solving the bond
    pricing equation for y with annual coupons and par 100:

        price = C * (1 - v^m) / y + (100 + C * frac) * v^n,
        v = 1 / (1 + y), m = floor(n), frac = n - m.

    Vectorised bisection; returns NaN where the price cannot be produced
    by any yield in [-90%, 500%]. Assumes no call/put, a clean price and
    annual coupons — see the tab's caveat. Do not present the result as
    an official YTM.
    """
    price = np.asarray(price, dtype=float)
    coupon = np.asarray(coupon, dtype=float)
    years = np.asarray(years, dtype=float)
    out = np.full(price.shape, np.nan, dtype=float)
    valid = (
        np.isfinite(price) & np.isfinite(coupon) & np.isfinite(years)
        & (price > 0) & (coupon >= 0) & (years > 0)
    )
    if not valid.any():
        return out
    p, c, n = price[valid], coupon[valid], years[valid]
    m = np.floor(n)
    frac = n - m

    def pv(y):
        y = np.where(y == 0, 1e-12, y)
        v = 1.0 / (1.0 + y)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            annuity = np.where(m > 0, c * (1.0 - v ** m) / y, 0.0)
            return annuity + (100.0 + c * frac) * v ** n

    lo = np.full(p.shape, -0.9)
    hi = np.full(p.shape, 5.0)
    bracketed = (pv(lo) >= p) & (pv(hi) <= p)
    lo_b, hi_b, p_b = lo[bracketed], hi[bracketed], p[bracketed]
    c_b, n_b, m_b, frac_b = c[bracketed], n[bracketed], m[bracketed], frac[bracketed]
    for _ in range(100):
        mid = 0.5 * (lo_b + hi_b)
        yv = np.where(mid == 0, 1e-12, mid)
        v = 1.0 / (1.0 + yv)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            annuity = np.where(m_b > 0, c_b * (1.0 - v ** m_b) / yv, 0.0)
            pv_mid = annuity + (100.0 + c_b * frac_b) * v ** n_b
        above = pv_mid > p_b
        lo_b = np.where(above, mid, lo_b)
        hi_b = np.where(above, hi_b, mid)
    res = np.full(p.shape, np.nan)
    res[bracketed] = 0.5 * (lo_b + hi_b)
    out[valid] = res
    return out * 100.0


def _clean_finra(raw: list[dict]) -> tuple[pd.DataFrame, dict]:
    """Clean the TRACE corporate bond list and compute approximate YTM.

    Drops rows with no last sale price, no/expired maturity, no trade in
    the last year, non-fixed coupons, or implausible price/coupon/yield
    values. Returns (cleaned dataframe, counts at each step).
    """
    today = dt.date.today()
    stats = {"raw": len(raw)}
    df = pd.DataFrame(raw)
    df["maturityDate"] = pd.to_datetime(df["maturityDate"], errors="coerce")
    df["lastTradeDate"] = pd.to_datetime(df["lastTradeDate"], errors="coerce")
    df["lastSalePrice"] = pd.to_numeric(df["lastSalePrice"], errors="coerce")
    df["couponRate"] = pd.to_numeric(df["couponRate"], errors="coerce")
    df["lastSaleYield"] = pd.to_numeric(
        df["lastSaleYield"] if "lastSaleYield" in df.columns else np.nan,
        errors="coerce",
    )
    # Convertible count in the raw list (the converts tab reports it).
    # Values may be booleans or "True"/"False" strings — normalise both.
    if "isConvertible" in df.columns:
        stats["convertible"] = int(
            df["isConvertible"].astype(str).str.lower().eq("true").sum()
        )
    else:
        stats["convertible"] = 0

    df = df[df["lastSalePrice"].notna()]
    stats["with_price"] = len(df)
    df = df[df["maturityDate"].notna() & (df["maturityDate"].dt.date > today)]
    stats["unmatured"] = len(df)
    cutoff = pd.Timestamp(today) - pd.Timedelta(days=FINRA_TRADE_RECENCY_DAYS)
    df = df[df["lastTradeDate"].notna() & (df["lastTradeDate"] >= cutoff)]
    stats["traded_last_year"] = len(df)

    # Strips are zero-coupon by construction; a missing coupon is 0.
    df.loc[df["couponType"] == "Strip", "couponRate"] = (
        df.loc[df["couponType"] == "Strip", "couponRate"].fillna(0.0)
    )
    df["years_to_maturity"] = (
        df["maturityDate"] - pd.Timestamp(today)
    ).dt.days / 365.25
    fixed = df["couponType"].isin(FINRA_FIXED_COUPON_TYPES) & df["couponRate"].notna()
    df = df[fixed & (df["couponRate"] >= 0) & (df["couponRate"] <= FINRA_MAX_COUPON_PCT)]
    stats["fixed_coupon"] = len(df)

    df = df.copy()
    df["approx_ytm_pct"] = _approx_ytm_pct(
        df["lastSalePrice"], df["couponRate"], df["years_to_maturity"]
    )
    # The lower YTM bound exists to drop junk rows, but on a convert a
    # deeply negative YTM reflects equity option value, not junk — so
    # converts are exempt from the lower bound (the +30% cap still
    # applies to every row).
    is_conv = (
        df["isConvertible"].astype(str).str.lower().eq("true")
        if "isConvertible" in df.columns
        else False
    )
    df = df[
        (df["approx_ytm_pct"] <= FINRA_YTM_MAX_PCT)
        & (is_conv | (df["approx_ytm_pct"] >= FINRA_YTM_MIN_PCT))
    ]
    stats["with_sane_ytm"] = len(df)
    if "isConvertible" in df.columns:
        stats["convertible_clean"] = int(
            df["isConvertible"].astype(str).str.lower().eq("true").sum()
        )
    else:
        stats["convertible_clean"] = 0
    return df, stats


@st.cache_data(ttl=86_400, show_spinner=False)  # 1 day
def fetch_finra_bonds(
    cache_version: int = _FINRA_CACHE_VERSION,
) -> tuple[pd.DataFrame, dict]:
    """Full FINRA TRACE corporate/agency bond list, cleaned, with an
    approximate yield to maturity per bond.

    Returns (dataframe, stats). The raw list is ~306,000 rows and takes
    ~15 seconds to fetch; it is cached for a day. Raises on failure.
    The cache_version argument exists only to bust that cache when the
    cleaning changes (see _FINRA_CACHE_VERSION).
    """
    try:
        from openbb_finra.models.bond_list import FinraBondListFetcher
    except ImportError as exc:
        raise RuntimeError(
            "The FINRA tab needs the `openbb-finra` package, which is not "
            "installed in this environment."
        ) from exc
    import asyncio

    query = FinraBondListFetcher.transform_query({"bond_type": "CA"})
    raw = asyncio.run(FinraBondListFetcher.aextract_data(query, {}))
    df, stats = _clean_finra(raw)
    stats["fetch_version"] = cache_version
    df = df.rename(columns={
        "cusip": "CUSIP",
        "issuerName": "Issuer",
        "couponRate": "Coupon %",
        "lastSalePrice": "Last sale price (% of par)",
        "approx_ytm_pct": "Approx YTM %",
        "lastSaleYield": "Last sale yield % (TRACE)",
        "maturityDate": "Maturity date",
        "years_to_maturity": "Years to maturity",
        "traceGradeCode": "TRACE grade",
        "isCallable": "Callable",
        "isConvertible": "Convertible",
        "is144A": "Rule 144A",
        "industryGroup": "Industry",
        "lastTradeDate": "Last trade date",
    })
    df["Maturity date"] = pd.to_datetime(df["Maturity date"]).dt.date
    df["Last trade date"] = pd.to_datetime(df["Last trade date"]).dt.date
    return df, stats


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def render_yield_curve_tab() -> None:
    st.header("US Treasury yield curve")
    st.write(
        "Daily par yield curve rates from the US Department of the Treasury "
        "(official XML feed, no key). Curves are end-of-day, business days only."
    )
    try:
        with st.spinner("Fetching the Treasury yield curve…"):
            curves, latest, one_month, one_year = get_curves()
    except Exception as exc:  # noqa: BLE001 — show, don't hang
        st.error(
            "Could not fetch the Treasury yield curve right now "
            f"({_short_err(exc)}). Please try again later."
        )
        return

    latest_date = curves.index[-1]
    st.caption(f"Latest curve: {latest_date:%d %B %Y}")
    two_s10s = latest["10 Yr"] - latest["2 Yr"]
    c1, c2, c3 = st.columns(3)
    c1.metric("10-year yield", f"{latest['10 Yr']:.2f}%")
    c2.metric("2-year yield", f"{latest['2 Yr']:.2f}%")
    c3.metric(
        "2s10s spread",
        f"{two_s10s:+.2f} pp",
        help="10-year minus 2-year yield. Negative = inverted curve.",
    )

    plot_rows = []
    for label, series in [
        (f"{latest_date:%d %b %Y} (latest)", latest),
        (f"{one_month.name:%d %b %Y} (1 month ago)", one_month),
        (f"{one_year.name:%d %b %Y} (1 year ago)", one_year),
    ]:
        if series is None:
            continue
        for (tenor, years), value in zip(TENORS, series):
            plot_rows.append(
                {"Curve": label, "Years": years, "Tenor": tenor, "Yield %": value}
            )
    fig = px.line(
        pd.DataFrame(plot_rows),
        x="Years", y="Yield %", color="Curve",
        markers=True, hover_data=["Tenor"],
        title="Treasury par yield curve",
    )
    fig.update_layout(xaxis_title="Maturity (years)", yaxis_title="Yield (%)")
    st.plotly_chart(fig, width="stretch")

    st.subheader("Latest curve — table")
    st.dataframe(
        latest.to_frame(name=f"{latest_date:%Y-%m-%d}").T.style.format("{:.2f}"),
        width="stretch",
    )


def render_screener_tab() -> None:
    st.header("Bond screener")
    st.info(
        "Data: TradingView's public bond scanner, called directly "
        "(unofficial, no key). Unauthenticated, the scanner returns "
        "only its **top 10 matches, sorted by S&P rating**, and ignores "
        "server-side filters — so the filters below are applied here, in "
        "Python, to those rows. This is a useful top-rated watchlist, not a "
        "full-universe screen. It can break or be rate-limited if TradingView "
        "changes the endpoint (that is what killed `tvscreener` on 30 Nov 2026)."
    )
    try:
        with st.spinner("Fetching bonds from TradingView…"):
            df, total = fetch_bonds()
    except Exception as exc:  # noqa: BLE001 — show, don't hang
        st.error(
            "Could not fetch bonds from TradingView right now "
            f"({_short_err(exc)}). Please try again later."
        )
        return

    st.caption(f"Scanner universe: {total:,} bonds · rows returned: {len(df)}")

    st.sidebar.header("Filters")
    ytm_min, ytm_max = st.sidebar.slider(
        "Yield to maturity (%)", -2.0, 15.0, (0.0, 10.0), step=0.25,
    )
    max_years = st.sidebar.slider("Max years to maturity", 1, 30, 30)
    ig_only = st.sidebar.checkbox("Investment grade only (S&P BBB- or better)", value=False)
    countries = sorted(df["Country"].dropna().unique().tolist())
    chosen_countries = st.sidebar.multiselect("Country", countries, default=countries)
    ratings = sorted(df["S&P rating"].dropna().unique().tolist())
    chosen_ratings = st.sidebar.multiselect("S&P rating", ratings, default=ratings)

    filtered = df[
        df["Yield to maturity %"].between(ytm_min, ytm_max)
        & df["Years to maturity"].le(max_years)
        & df["Country"].isin(chosen_countries)
        & df["S&P rating"].isin(chosen_ratings)
    ]
    if ig_only:
        filtered = filtered[filtered["S&P rating"].isin(INVESTMENT_GRADE)]
    filtered = filtered.sort_values("Yield to maturity %", ascending=False).head(500)

    if filtered.empty:
        st.warning(
            "No bonds match those filters in the rows returned. Loosen the "
            "yield / maturity / rating filters, or note the 10-row cap above."
        )
        return

    st.subheader(f"{len(filtered)} bond(s)")
    st.dataframe(filtered, width="stretch")

    st.subheader("Yield to maturity vs years to maturity")
    fig = px.scatter(
        filtered,
        x="Years to maturity",
        y="Yield to maturity %",
        color="S&P rating",
        hover_data=["Bond", "Coupon %", "Country", "Maturity date"],
        title="Yield vs maturity, coloured by S&P rating",
    )
    st.plotly_chart(fig, width="stretch")


def render_finra_tab() -> None:
    st.header("US corporate bonds (FINRA TRACE)")
    st.info(
        "Data: the full FINRA TRACE corporate & agency bond list via the "
        "`openbb-finra` package (official TRACE data, no key). This is a "
        "real full-universe screen — about 300,000 bonds at fetch time — "
        "not the 10-row TradingView watchlist in the other tab.\n\n"
        "**Yield to maturity is approximate.** TRACE does not report a "
        "yield to maturity, so the \"Approx YTM %\" column solves the bond "
        "pricing equation from each bond's last sale price, coupon and "
        "maturity. It assumes no call or put, a clean price and annual "
        "coupons, and is only computed for fixed-coupon bonds (floating, "
        "range and step-up coupons are excluded). Do not treat it as an "
        "official YTM. Where TRACE also reports a last-sale yield, the "
        "two agree to a median of 0.03 percentage points (checked "
        "30 Nov 2026 on ~32,000 bonds). Rows with no trade in the last "
        "year, no price, or an implausible price/coupon are dropped — "
        "see the counts below."
    )
    try:
        with st.spinner(
            "Fetching ~300,000 US corporate bonds from FINRA TRACE — "
            "first load takes about 15 seconds, then it is cached for a day…"
        ):
            df, stats = fetch_finra_bonds()
    except Exception as exc:  # noqa: BLE001 — show, don't hang
        st.error(
            "Could not fetch the FINRA TRACE bond list right now "
            f"({_short_err(exc)}). Please try again later."
        )
        return

    st.caption(
        f"TRACE list: {stats['raw']:,} bonds · with a last sale price: "
        f"{stats['with_price']:,} · unmatured: {stats['unmatured']:,} · "
        f"traded in the last year: {stats['traded_last_year']:,} · "
        f"fixed-coupon: {stats['fixed_coupon']:,} · "
        f"with a sane approximate YTM: {stats['with_sane_ytm']:,} · "
        f"last trade in the data: {df['Last trade date'].max():%d %B %Y}"
    )
    if df.empty:
        st.warning("No bonds survived cleaning. Please try again later.")
        return

    # Filters — in the main area (not the sidebar: the sidebar already
    # holds the TradingView tab's filters, and the two would collide).
    f1, f2, f3 = st.columns(3)
    ytm_min = f1.slider("Minimum approx YTM (%)", 0.0, 15.0, 0.0, step=0.25)
    max_years = f2.slider("Max years to maturity", 1, 50, 30)
    ig_only = f3.checkbox(
        "Investment grade only", value=False,
        help="TRACE grade is not 'High Yield'.",
    )
    g1, g2 = st.columns([2, 1])
    issuer_query = g1.text_input(
        "Issuer name contains", value="",
        placeholder="e.g. Apple — TRACE abbreviates names (MTRS = General Motors)",
    )
    exclude_144a = g2.checkbox(
        "Exclude Rule 144A", value=False,
        help="Rule 144A bonds are private placements, generally not "
        "available to retail investors.",
    )

    filtered = df[
        df["Approx YTM %"].ge(ytm_min)
        & df["Years to maturity"].le(max_years)
    ]
    if ig_only:
        filtered = filtered[filtered["TRACE grade"] != "High Yield"]
    if exclude_144a:
        filtered = filtered[~filtered["Rule 144A"].fillna(False)]
    if issuer_query.strip():
        filtered = filtered[
            filtered["Issuer"].str.contains(issuer_query.strip(), case=False, na=False)
        ]
    filtered = filtered.sort_values("Approx YTM %", ascending=False)

    if filtered.empty:
        st.warning(
            "No bonds match those filters. Loosen the minimum yield, "
            "raise the max maturity, or clear the issuer search."
        )
        return

    st.subheader(f"{len(filtered):,} bond(s) match")
    display_cols = [
        "CUSIP", "Issuer", "Coupon %", "Last sale price (% of par)",
        "Approx YTM %", "Last sale yield % (TRACE)", "Maturity date",
        "Years to maturity", "TRACE grade", "Callable", "Rule 144A",
        "Industry", "Last trade date",
    ]
    table = filtered[display_cols].head(5_000)
    st.dataframe(table, width="stretch")
    if len(filtered) > len(table):
        st.caption(
            f"Table shows the top {len(table):,} by approximate YTM "
            f"(of {len(filtered):,} matching)."
        )

    st.subheader("Approximate YTM vs years to maturity")
    if len(filtered) > 5_000:
        plot_idx = np.linspace(0, len(filtered) - 1, 5_000).astype(int)
        plot_df = filtered.iloc[plot_idx]
        st.caption("Scatter shows an evenly spaced sample of 5,000 of the matching bonds.")
    else:
        plot_df = filtered
    fig = px.scatter(
        plot_df,
        x="Years to maturity",
        y="Approx YTM %",
        color="TRACE grade",
        hover_data=["Issuer", "Coupon %", "Last sale price (% of par)", "Maturity date"],
        title="Approximate YTM vs maturity, coloured by TRACE grade",
    )
    st.plotly_chart(fig, width="stretch")


def render_converts_tab() -> None:
    st.header("Convertible bonds")
    st.info(
        "Data: the same FINRA TRACE list as the US corporate bonds tab — "
        "this tab just filters it to the bonds TRACE flags as convertible. "
        "It reuses that tab's cached fetch, so there is no second download.\n\n"
        "**What this tab cannot show.** TRACE reports no conversion price, "
        "conversion ratio or underlying ticker, so there is no conversion "
        "premium, parity or delta here. **Price vs par is a rough moneyness "
        "proxy**: above par leans equity-like, below par leans credit-like. "
        "A negative approx YTM on a convert usually reflects equity option "
        "value, not a loss.\n\n"
        "The same cleaning as the FINRA tab applies (fixed coupons only, a "
        "trade in the last year, approx YTM no higher than +30%) — except "
        "converts are exempt from the FINRA tab's −2% lower YTM bound, "
        "so the most equity-like names trading far above par are included."
    )
    try:
        with st.spinner(
            "Fetching ~300,000 US corporate bonds from FINRA TRACE — "
            "first load takes about 15 seconds, then it is cached for a day…"
        ):
            df, stats = fetch_finra_bonds()
    except Exception as exc:  # noqa: BLE001 — show, don't hang
        st.error(
            "Could not fetch the FINRA TRACE bond list right now "
            f"({_short_err(exc)}). Please try again later."
        )
        return

    st.caption(
        f"TRACE list: {stats['raw']:,} bonds · convertible bonds in the "
        f"list: {stats.get('convertible', 0):,} · surviving cleaning: "
        f"{stats.get('convertible_clean', 0):,} · last trade in "
        f"the data: {df['Last trade date'].max():%d %B %Y}"
    )
    if df.empty:
        st.warning("No bonds survived cleaning. Please try again later.")
        return
    if "Convertible" not in df.columns:
        # A cached fetch from before the converts tab existed.
        st.info("The bond data is still refreshing with the new converts "
                "cleaning — please try again in a minute.")
        return

    converts = df[
        df["Convertible"].astype(str).str.lower().eq("true")
    ].copy()
    converts["Price vs par %"] = (
        converts["Last sale price (% of par)"] / 100.0 - 1.0
    ) * 100.0
    if converts.empty:
        st.warning("No convertible bonds survived cleaning. Please try again later.")
        return

    # Filters — in the main area, mirroring the FINRA tab. Keys are
    # namespaced ("conv_...") because the FINRA tab has widgets with
    # the same labels, and Streamlit IDs are global, not per-tab.
    f1, f2, f3 = st.columns(3)
    par_filter = f1.selectbox(
        "Price vs par",
        ["All", "Above par (price > 100)", "Below par (price < 100)"],
        key="conv_par_filter",
    )
    min_years = f2.slider("Min years to maturity", 0, 50, 0, key="conv_min_years")
    max_years = f3.slider("Max years to maturity", 1, 50, 30, key="conv_max_years")
    g1, g2, g3 = st.columns([2, 1, 1])
    issuer_query = g1.text_input(
        "Issuer name contains", value="",
        placeholder="e.g. Apple — TRACE abbreviates names (MTRS = General Motors)",
        key="conv_issuer_query",
    )
    ig_only = g2.checkbox(
        "Investment grade only", value=False,
        help="TRACE grade is not 'High Yield'.",
        key="conv_ig_only",
    )
    exclude_144a = g3.checkbox(
        "Exclude Rule 144A", value=False,
        help="Rule 144A bonds are private placements, generally not "
        "available to retail investors.",
        key="conv_exclude_144a",
    )

    filtered = converts[
        converts["Years to maturity"].between(min_years, max_years)
    ]
    if par_filter.startswith("Above"):
        filtered = filtered[filtered["Price vs par %"] > 0]
    elif par_filter.startswith("Below"):
        filtered = filtered[filtered["Price vs par %"] < 0]
    if ig_only:
        filtered = filtered[filtered["TRACE grade"] != "High Yield"]
    if exclude_144a:
        filtered = filtered[~filtered["Rule 144A"].fillna(False)]
    if issuer_query.strip():
        filtered = filtered[
            filtered["Issuer"].str.contains(issuer_query.strip(), case=False, na=False)
        ]
    filtered = filtered.sort_values("Price vs par %", ascending=False)

    if filtered.empty:
        st.warning(
            "No convertible bonds match those filters. Loosen the maturity "
            "range, clear the issuer search, or switch price vs par to All."
        )
        return

    st.subheader(f"{len(filtered):,} convertible bond(s) match")
    display_cols = [
        "CUSIP", "Issuer", "Coupon %", "Maturity date",
        "Years to maturity", "Last sale price (% of par)",
        "Price vs par %", "Approx YTM %", "Last sale yield % (TRACE)",
        "TRACE grade", "Last trade date", "Rule 144A",
    ]
    table = filtered[display_cols].head(5_000)
    st.dataframe(table, width="stretch")
    if len(filtered) > len(table):
        st.caption(
            f"Table shows the top {len(table):,} by price vs par "
            f"(of {len(filtered):,} matching)."
        )

    st.subheader("Last sale price vs years to maturity")
    fig = px.scatter(
        filtered,
        x="Years to maturity",
        y="Last sale price (% of par)",
        color="Approx YTM %",
        hover_data=["Issuer", "Coupon %", "Price vs par %", "Maturity date"],
        title="Last sale price vs maturity, coloured by approx YTM %",
    )
    st.plotly_chart(fig, width="stretch")


def main() -> None:
    st.set_page_config(page_title="Bond screener", layout="wide")
    st.title("Bond screener")
    st.caption("Free data, no API keys. See the notes in each tab for sources and limits.")
    tab_curve, tab_screen, tab_finra, tab_converts = st.tabs(
        ["Yield curve", "Bond screener", "US corporate bonds (FINRA TRACE)",
         "Convertible bonds"]
    )
    with tab_curve:
        render_yield_curve_tab()
    with tab_screen:
        render_screener_tab()
    with tab_finra:
        render_finra_tab()
    with tab_converts:
        render_converts_tab()


if __name__ == "__main__":
    main()
