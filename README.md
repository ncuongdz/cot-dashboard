# Minimal COT Dashboard (ES / NQ / VIX)

A static, English-language CFTC TFF Futures Only dashboard. It reads the complete available history for each selected market directly from the CFTC Socrata API.

## What is included

- ES, NQ and VIX market selector.
- Trader group selector: Asset Manager, Leveraged Funds, Dealer, Other Reportables and Non-Reportables.
- History selector: 1, 3, 5, 10 years or all available history.
- Net Position chart and Open Interest chart with a rolling 12-week average.
- A 12-week average summary row at the top of the table.
- Current report date and next scheduled CFTC release date.
- Refresh button to request fresh data from the CFTC; browser local storage is used only as a fallback cache.

## Data source / database

No separate database is required for this minimal version. The source of truth is the CFTC's public TFF Futures Only dataset (`gpe5-46if`). The page requests the selected market's complete history (up to 5,000 records) from that dataset. It tries the current CFTC Data Hub host (`publicreportinghub.cftc.gov`) first and the legacy public reporting host as a fallback. The parser uses the dataset's actual API field names, including `open_interest_all`. CFTC says TFF history is available from June 13, 2006. The browser stores a local cache to make the dashboard usable if the CFTC API is temporarily unavailable.

This architecture is intentionally simple for GitHub Pages. GitHub Pages is static hosting and cannot write refreshed data back into a server database. If a permanent mirrored database or automatic scheduled snapshots are desired later, add a GitHub Actions sync workflow or a small backend; that is not necessary for the current three-market dashboard.

## Publish with GitHub Pages

1. Sign in to GitHub and create a new **public** repository, for example `cot-dashboard`.
2. Upload `index.html` to the repository root. You may also upload this `README.md`.
3. Open **Settings → Pages**.
4. Under **Build and deployment**, choose **Deploy from a branch**.
5. Choose branch **main** and folder **/(root)**, then click **Save**.
6. Wait for GitHub Pages to finish deploying. The site URL will appear in the Pages section, usually `https://YOUR-USERNAME.github.io/cot-dashboard/`.
7. Open the URL. The first load fetches the full history from CFTC. Select a market and trader group; use the period dropdown to change the visible history.

## Important notes

- The CFTC API is public and generally does not require an API token. Avoid excessive repeated requests.
- `Refresh data` fetches a fresh copy for the selected market. Opening or reloading the page also fetches data; local storage is only used if the live request fails.
- CFTC's publication calendar can change around federal holidays. The date shown in the page is a lightweight schedule estimate; check the official CFTC release schedule for authoritative dates.
- This dashboard displays CFTC positioning data, not trade signals or investment advice.
