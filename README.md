# Bond screener

A free, standalone Streamlit app for screening bonds and watching the
US Treasury yield curve — no API keys needed. Built with Streamlit + Plotly.

## What it does

- **Yield curve tab** — US Treasury daily par yield curve (official US
  Treasury XML feed), plotted for the latest date vs 1 month ago vs 1 year
  ago, with the 10-year yield, 2-year yield and the 2s10s spread, plus a
  table of the latest curve.
- **Bond screener tab** — global bonds from TradingView's public bond
  scanner, with sidebar filters for yield to maturity, max years to
  maturity, investment grade only, country and S&P rating; a sortable
  table and a Plotly scatter of yield to maturity vs years to maturity,
  coloured by S&P rating. **This tab returns only the top 10 bonds**
  (see caveats) — for a real screen, use the FINRA tab.
- **US corporate bonds tab (FINRA TRACE)** — the full TRACE corporate
  & agency bond list (~300,000 bonds), with filters for minimum
  approximate yield to maturity, max years to maturity, investment
  grade only, issuer name and Rule 144A; a sortable table and a Plotly
  scatter of approximate yield to maturity vs years to maturity,
  coloured by TRACE grade. Yield to maturity is **approximate** (see
  caveats).

## Data sources and caveats

- **Yield curve:** US Department of the Treasury, daily par yield curve
  rates XML feed (`home.treasury.gov/.../pages/xml?data=daily_treasury_yield_curve`),
  free, no key. Falls back to parsing the Treasury HTML table for the same
  month. Business days only; published late afternoon US time.
- **Bonds:** TradingView's public bond scanner via the
  `tradingview-screener` package (unofficial wrapper, no key).
  **Important limits, verified 30 Nov 2026:**
  - The `tvscreener` package this app was originally planned around was
    discontinued on 30 Nov 2026 after a cease-and-desist notice from
    TradingView, Inc., and now contains no code. `tradingview-screener`
    (v3.2.2) is its replacement, hitting the same public endpoints.
  - Unauthenticated, the scanner returns only its **top 10 matches,
    sorted by S&P rating (best first)** and ignores server-side filters,
    sorts and pagination. All filters in the app are therefore applied
    in Python to those returned rows. It is a top-rated watchlist, not a
    full-universe screen — a filtered query still reports the full
    universe size (~35,800 bonds) but only ever returns 10 rows.
  - It can break or be rate-limited if TradingView changes the endpoint.
    The app shows a friendly error instead of hanging if a fetch fails.
- **FINRA TRACE (US corporate bonds tab):** the full TRACE corporate
  & agency bond list via the `openbb-finra` package (official FINRA
  data, free, no key). Verified 30 Nov 2026: the list returns
  **306,028 bonds in ~16 seconds**, each with CUSIP, issuer, coupon
  rate/type, maturity, last sale price, last trade date, TRACE grade
  (Investment Grade / High Yield), callable/convertible flags and
  Rule 144A status. It is cached for 24 hours; the first load of the
  tab takes ~15 seconds.
  - **Approximate yield to maturity — read this.** TRACE does not
    report a yield to maturity, so the app computes one by solving the
    bond pricing equation from last sale price, coupon and maturity,
    assuming no call/put, a clean price and annual coupons. It is only
    computed for fixed-coupon bonds ("Fixed Plain Vanilla", "Fixed Zero
    Coupon", "Strip"); floating, range, step-up and fixed-then-floating
    coupons are excluded because no fixed-coupon YTM exists for them.
    Where TRACE also reports a last-sale yield, the computed figure
    agrees to a median of 0.03 percentage points (checked 30 Nov 2026
    on ~32,000 bonds). It is labelled "Approx YTM %" everywhere.
  - **Cleaning:** rows are dropped if they have no last sale price
    (about half the list has never traded), no/expired maturity, or no
    trade in the last year, and rows with implausible data are dropped
    (coupon above 25%, or a computed yield outside −2% to +30% —
    TRACE carries junk rows such as a 248% coupon or a price of 9,970%
    of par). After cleaning, ~49,000 bonds remain (exact count
    shown in the tab). Stale/matured paper (e.g. Lehman 2008) is
    removed by these filters.
  - TRACE reports no usable rating letter for most bonds (S&P rating
    is present for only ~25% of the list), so the tab grades by
    TRACE grade instead of a rating letter.
- **FRED** CSV downloads were tested on 30 Nov 2026 and timed out
  repeatedly from the test machine, so FRED is not used.
- Nothing here is investment advice. Yields and ratings are as reported
  by the sources at fetch time; the app caches the yield curve for a day,
  TradingView bonds for an hour and the FINRA TRACE list for a day.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Push this folder to a GitHub repo (e.g. `bond-screener`).
2. At [share.streamlit.io](https://share.streamlit.io), create a new app:
   repository = your repo, branch = `main`, main file path = `app.py`.
3. Deploy. Streamlit redeploys automatically on every push to `main`.

No secrets or API keys are needed.
