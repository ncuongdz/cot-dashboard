# Minimal COT Dashboard (ES / NQ / VIX)

A static CFTC TFF Futures Only dashboard showing the most recent 1 year of reports.

## How it works

1. The **Update CFTC TFF data** workflow runs `scripts/build_cot_data.py` daily (or manually).
2. The script downloads the CFTC annual archives `fut_fin_txt_YEAR.zip` (current and previous year) and writes `data/cot-tff.json`.
3. `index.html` only reads that JSON file. The browser never calls the CFTC. The script also reads the official release schedule; `index.html` keeps a built-in copy through 2027 as a backup.

GitHub Pages: **Settings → Pages → Deploy from a branch → main / (root)**.

The build-time download approach follows [hd-o/cot-perspective](https://github.com/hd-o/cot-perspective).

This dashboard shows positioning data, not trade signals or investment advice.
