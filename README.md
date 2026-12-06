# Daily Scan

Your NSE daily scan as a website + phone app.

- **Scan tab:** List 1, Watchlist A, Watchlist B and "In both" with Copy buttons (TradingView format), last 30 trading days, 30-day repeaters
- **Spread tab:** Bid/Ask spread %, 5-min ATRP %, Spread/ATR verdicts, 100-entry history
- **Entry-Exit tab:** shares + entry price, margin, SL % / Target % of capital employed, 20-entry history

It runs by itself every weekday at 7:15 PM IST (retry at 9 PM).

## Files
| File | What it does |
|---|---|
| `scanner/config.py` | **All scan rules** (₹50 cr, ATR 2–4%, 1.5x volume…). Edit numbers here. |
| `scanner/scan.py` | Downloads NSE bhavcopy, keeps ~70 days, builds the lists |
| `.github/workflows/daily-scan.yml` | The automatic daily run |
| `docs/` | The website / app |

## Manual run
GitHub → **Actions** tab → **Daily scan** → **Run workflow**.

The first run downloads about 3 months of NSE data, so it takes 3–5 minutes and fills the last 30 days of history at once.
