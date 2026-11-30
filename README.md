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
  coloured by S&P rating.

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
- **FRED** CSV downloads were tested on 30 Nov 2026 and timed out
  repeatedly from the test machine, so FRED is not used.
- **FINRA TRACE via `openbb-finra`** was also tested: it installs, but a
  first query did not return within 120 seconds, so it was not used — too
  slow/heavy for a fast-loading Streamlit app.
- Nothing here is investment advice. Yields and ratings are as reported
  by the sources at fetch time; the app caches the yield curve for a day
  and bonds for an hour.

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
