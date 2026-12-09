# NSE Trader (Indian stock market tools for Claude Code)

Analysis and day-trading tools for NSE stocks. Plain Python (3.8+), nothing to install,
no API key, no login. Nothing here places an order: it prints a ticket you place yourself
in Zerodha / Groww / Upstox.

## Browser app: Munimji

Double-click `Munimji.bat` (or run `python -m nse web`). The browser opens
http://localhost:8005. Type a share name, NSE symbol or 6-digit BSE code (all NSE + BSE
equities are in the dropdown) and the rupee amount. The share card shows loss at the stop vs
profit at the target on one bar, day 1-5 estimates, the 6-month chart, and folding sections for
reasons, news, intraday record, quarterly results and the plan.
The app runs only on this PC (127.0.0.1); keep the black window open while using it.

**Theme** button (top right) switches the look; the numbers are the same in every theme:
Raat (dark terminal), Din (light, for daylight), Bahi-khata (red ledger, handwritten figures),
LED board (Dalal Street ticker) or Auto (follows the computer's light/dark setting). It also
has Dikhawat: Poora / Chhota (compact rows) and Akshar: Aam / Bada (bigger text). The choice
is saved in that browser.

At the top sits **Munimji ka radar**: the live Top 5 of Nifty 500, re-ranked every 2 minutes in
market hours from each stock's own past record, today's move and opening-range breakout,
NSE filings (orders, buybacks, regulatory orders), results dates and bad headlines. Each pick
shows shares for your amount, stop and target in rupees, past odds, and a day-wise (days 1-5)
estimate. Urgent alerts (stop or target reached, order won, regulatory action, Nifty down 1%+)
beep and can show desktop notifications ("Alert chalu karo"). Terminal: `python -m nse radar`.

## Use it in Claude Code

Open Claude Code in `C:\Market` and ask in plain words, or use the skills:

| skill | what it does |
| --- | --- |
| `/nse-analyze` | full analysis of one stock |
| `/nse-scan` | find setups in Nifty 50/100/200/500 or F&O stocks |
| `/nse-news` | NSE filings, results dates, headlines |
| `/nse-daytrade` | one intraday trade, start to finish |
| `/nse-verify` | check the data against NSE's official bhavcopy |

## Or run it yourself (PowerShell, from C:\Market)

```
python -m nse status
python -m nse analyze RELIANCE
python -m nse scan daily --index nifty200
python -m nse scan orb --index nifty100
python -m nse news TCS INFY
python -m nse entry check SBIN --setup orb
python -m nse plan --target 2R --write
python -m nse backtest --write
python -m nse size --write
python -m nse risk
python -m nse ticket
python -m nse alerts add --from-plan
python -m nse alerts watch
python -m nse journal add --symbol SBIN --qty 50 --entry 958.6 --exit 965 --setup orb
python -m nse journal stats
python -m nse verify --index nifty50
python -m unittest discover -s tests
node tests/ui/ui_test.mjs           # browser tests, offline (needs Chrome or Edge)
python tests/coverage_report.py     # test coverage, standard library only
node tests/ui/live_smoke.mjs        # checks the running app (start Munimji first)
```

Audit, decisions and test results: `reports/phase1-audit.md`.

Replay a past moment (5-minute data goes back 60 days):

```
$env:NSE_NOW="2026-10-22 10:15"; python -m nse scan orb --index nifty50; Remove-Item Env:NSE_NOW
```

## Your limits

`trader\config.json` is created on first run: capital, max loss per trade, daily loss limit,
trades per day, minimum reward:risk, entry window, flat-by time, leverage (1 = none),
shorts (off), and the broker charge rates (Zerodha's by default). Edit it to match you.

## Data sources

- Prices: Yahoo Finance chart data for `.NS` symbols (free, unofficial, can lag a little).
- Checked against: NSE bhavcopy (official end-of-day prices and delivery %).
- NSE: index lists, price bands, F&O list, trading holidays, results calendar, filings.
- Headlines: Google News (India).

## How accurate is it

What is exact or checked: daily prices (match NSE's bhavcopy; `verify` shows it), charges
(Zerodha formula, unit-tested), indicators (RSI tested against the published reference),
and the same rule applied the same way in the scanner, the entry timer and the backtest.

What no tool can do: predict the future. The backtest and the "what happened next" numbers
describe the past, with their sample sizes and ranges. Treat them as a reality check.
Known data limit: Yahoo's 09:15 five-minute bar misses the opening-auction print, so the
tools add the official open to the opening range.

Not investment advice. SEBI's own study found about 7 in 10 individual intraday traders
lost money (FY 2022-23). Trade small, follow your stop, and talk to a SEBI-registered
adviser for advice.
