---
name: nse-daytrade
description: End-to-end intraday trade on NSE - entry timing, stop and target plan, 60-session backtest plus 10,000-run simulation, position size with all Indian charges (STT, GST, stamp, exchange), risk check against the user's limits, an order ticket for Zerodha/Groww/Upstox, alerts, and a trade journal. Use when the user wants to take, plan, size or check an intraday trade, or asks "is trade me kitna risk hai".
---

# NSE day-trade pipeline

Run from the project root (the folder that contains `nse/`). Each step reads what the last one
wrote in `trader/`. Nothing here places an order: the user types it into their broker app.

```
python -m nse status                                   # market open? holidays? the user's limits
python -m nse entry check SYMBOL --setup orb           # waiting / triggered / expired  (orb or pdhl)
python -m nse plan SYMBOL --target 2R --write          # stop (mid, range, bar, atr:1.5, pct:1, price)
python -m nse backtest --write                         # 59 real sessions + 10,000 simulations
python -m nse size --write                             # quantity from max loss, charges included
python -m nse risk                                     # PASS / BLOCK with reasons
python -m nse ticket                                   # exact orders to place, READY or NOT READY
python -m nse alerts add --from-plan                   # stop, target, flat-by time
python -m nse alerts watch                             # beeps when one fires
python -m nse journal add --symbol S --qty N --entry P --exit P --setup orb
python -m nse journal stats                            # the user's real win rate after charges
```

`entry watch SYMBOL` re-checks every 30 s and beeps on the trigger.

## Limits

`trader/config.json` holds capital, max loss per trade, daily loss limit, trades per day, minimum
reward:risk, entry window (09:30-14:30), flat-by (15:10), leverage (default 1 = none), shorts (off),
broker charge rates, and `block_no_edge` (true: a NO EDGE backtest blocks the trade). Ask the user
for their capital and max loss before the first trade, and edit the file for them.

## Rules for you

- Run the steps in order. Never skip `risk`. Never present a ticket that says NOT READY as tradeable.
- Report each step in 1-3 lines: the decision, the numbers, the next step.
- Backtest: say how many times the rule fired, the win rate range, and the verdict word.
  "NO EDGE" or "NOT ENOUGH HISTORY" means say so plainly; do not talk the user into the trade.
- Money: always show loss at stop and profit at target in rupees, after charges.
- If the market is closed, say the result is from the last session or a replay.
- No tool predicts the market with 99% accuracy. If asked, say what is accurate (data verified
  against NSE, exact charges, rules applied the same way every time) and what is not (the future).
- Never ask for or handle broker passwords, API keys or OTPs.
- Not investment advice. Most intraday traders lose money (SEBI study: ~70% of individual intraday
  traders made losses in FY23).
