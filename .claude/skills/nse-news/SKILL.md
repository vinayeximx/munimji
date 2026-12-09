---
name: nse-news
description: News check for NSE stocks - NSE corporate filings, upcoming results and board meetings, and Google News headlines, tagged by what usually moves a price (results, orders, stake sales, ratings, SEBI/regulator, M&A, dividends). Use when the user asks for news, "koi khabar", results date, or before any trade.
---

# NSE news monitor

Run from the project root (the folder that contains `nse/`):

```
python -m nse news SYMBOL [SYMBOL ...] --hours 24
```

Sources: NSE corporate announcements and event calendar (official), Google News RSS (India edition).

## How to report it

1. Results / board meeting date first. If it is today or tomorrow, say clearly: avoid intraday trades,
   the price can gap.
2. The 3-5 most important headlines (tagged results, regulator, m&a, stake, rating, order/deal),
   one line each, with the time.
3. Official NSE filings beat media headlines. Say if a headline is only a rumour or a "prediction"
   article (sites like "share price prediction" are not news).

Do not guess sentiment beyond what the headline says. Do not turn news into a buy/sell call.
