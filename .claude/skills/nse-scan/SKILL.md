---
name: nse-scan
description: Scan Nifty 50/100/200/500 or F&O stocks on NSE for trade setups - daily swing setups (breakout, pullback, oversold, NR7) with each stock's 5-year track record, or live intraday opening-range / previous-day-high breakouts with relative volume. Use when the user asks "aaj kya trade karu", "find stocks", "scanner", "breakout stocks", or for setups in the Indian market.
---

# NSE scanner

Run from the project root (the folder that contains `nse/`):

```
python -m nse scan daily --index nifty200            # after close / before open: next-session setups
python -m nse scan orb --index nifty100              # during market: opening-range breakouts (from 09:30)
python -m nse scan pdhl --index nifty100             # during market: previous-day high/low breakouts
```

For "abhi ke top 5" / "best stocks right now" use the radar (ranks Nifty 500 on past record,
today's move, NSE filings, results dates and bad news; gives rupees for an amount and day-wise
estimates for the next 5 days):

```
python -m nse radar --amount 10000
```

The browser app (`python -m nse web`, or `Munimji.bat`) shows the same radar live at the top of the page,
refreshing every 2 minutes in market hours, with urgent alerts (stop / target hit, order won,
regulatory order, Nifty falling 1%+).

Options: `--index nifty50|next50|nifty100|nifty200|nifty500|midcap150|smallcap250|fno`,
`--symbols TCS,INFY,WIPRO`, `--side long|short|both`, `--top 20`, `--min-rvol 1.5`, `--write`.

To replay a past moment (for learning): `$env:NSE_NOW="2026-10-22 10:15"; python -m nse scan orb ...;
Remove-Item Env:NSE_NOW`. Yahoo keeps 5-minute bars for 60 days.

## Reading the output

- daily: `n` = how many times this setup fired on this stock in 5 years; `win%` = hit 2 ATR before
  1 ATR; `exp R` = average result in units of risk. Breakeven at 2:1 is ~33% before charges.
  Prefer rows with n >= 10 and exp R > 0. "few samples" means the numbers are unreliable.
- orb/pdhl: `rvol` = trigger bar volume vs normal at that time (>1.5 strong). `since` = move after the
  trigger; a big move means the entry is gone, do not chase.
- `RESULTS` flag: results within a day or two. Avoid, prices can gap.
- The Nifty line gives market direction; breakouts against the market fail more often.

## How to report it

Short list of the top 3-5 with one line each, then the next step:
`python -m nse analyze SYMBOL` (daily) or the nse-daytrade flow (intraday). "No setups" is a valid,
good answer. Never call a setup a sure thing.
