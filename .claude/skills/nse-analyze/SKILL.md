---
name: nse-analyze
description: Full analysis of one Indian (NSE) stock - trend, momentum, levels, relative strength vs Nifty 50, delivery %, circuit band, results date, quarterly numbers, and the stock's own history of what happened next. Use when the user asks to analyse, check, review or "kya lagta hai" about an NSE stock like RELIANCE, TCS, HDFCBANK.
---

# NSE stock analysis

Run from the project root (the folder that contains `nse/`), PowerShell:

```
python -m nse analyze SYMBOL
```

- SYMBOL is the NSE symbol: RELIANCE, TCS, HDFCBANK, M&M, BAJAJ-AUTO. Not the company name.
  If the user gives a name, find the symbol (e.g. "Tata Motors" -> TATAMOTORS) and say which one you used.
- `--fwd 20` changes the "what happened next" window (default 10 sessions).
- `--amount 25000` sizes the profit/loss estimate to the user's money (default 10,000).
- BSE-only shares use `TICKER.BO`. The browser app (`python -m nse web` or `Munimji.bat`) shows
  the same numbers with a chart; suggest it when the user wants to browse.
- Also run `python -m nse news SYMBOL` when the user wants a full picture.

## How to report it

Keep it short and in the user's language (Hindi/Hinglish/English as they wrote).

1. One line: price, today's move, technical bias (BULLISH / BEARISH / MIXED) and score.
2. 3-5 bullets: the strongest reasons (+ and -) from the output.
3. Key levels: nearest support and resistance, ATR (normal daily move).
4. Warnings that matter: results date soon, trade-to-trade (BE) series, near circuit, MISMATCH vs NSE.
5. The history line, with its sample size: "jab chart aisa tha, 10 din baad 36% baar upar tha (n=72)".

## Rules

- Never promise a direction or a price. The bias is a summary of indicators, not a prediction.
  No tool can be 99% accurate about the future; say so if asked.
- Quote numbers exactly as printed. Do not invent targets.
- If `Verified ... MISMATCH` appears, tell the user to trust NSE's number.
- If the history sample is under 15, say there is too little history to judge.
- End with: not investment advice; check with a SEBI-registered adviser for decisions.
