---
name: nse-verify
description: Check data accuracy - compare Yahoo Finance prices used by the NSE tools against NSE's official bhavcopy (open, high, low, close, volume) for one day. Use when the user asks if the data is correct, accurate, reliable, or before trusting a result.
---

# Data accuracy check

Run from the project root (the folder that contains `nse/`):

```
python -m nse verify --index nifty50                    # latest published day
python -m nse verify RELIANCE TCS --date 2026-10-22     # specific stocks and day
```

NSE publishes the bhavcopy after the close (usually by 18:00 IST). Before that, the check uses the
previous session.

## How to report it

Give the three match rates (close, full OHLC, volume) and list any mismatches. Explain the known
limit in one line: Yahoo's 5-minute bars skip the opening-auction print, so intraday high/low can
differ from the official day high/low; the tools add the official open to the opening range for
this reason. Daily numbers are the ones checked against NSE.
