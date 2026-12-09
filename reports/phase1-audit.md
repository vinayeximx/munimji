# Munimji (C:\Market): Phase 1 audit report

- **Date:** Saturday 24 Oct 2026 (IST). NSE was closed, so live-market behaviour was checked from code and replays, not during trading hours.
- **Scope:** `C:\Market` only. The Laravel projects in `C:\xampp-8.2\htdocs` were not opened.
- **Phase:** 1, audit only. **No application code was changed in this phase.** The only new file is this report.
- **Update, later the same day:** Phases 2 to 4 are done. Every fix was tested first.
  - Section 9: H1 to H5 fixed, and the two unused APIs removed.
  - Section 10: M3, M4 and M5 fixed.
  - Section 11: everything else that could be fixed now.
  - Still open: the Python update (your action), and partial fixes for M13, L6 and L9. They are listed at the end of section 11.

---

## 1. Summary

**What it is.** A stock-market research tool for India, written in Python using only the standard library. It has:
- a command-line toolkit (`python -m nse ...`);
- a local web app called Munimji, on http://localhost:8005.

It reads public data from Yahoo, NSE, BSE and Google News. It shows rupee profit and loss after charges. **It never places orders.**

**Overall.**
- The app works end to end, and the security basics are sound:
  - The server listens only on this PC.
  - There are no secrets or passwords.
  - HTTPS certificate checks are on.
  - No code-injection paths were found.
  - Every path-traversal attempt was refused.
- The real risks are of two kinds:
  - **Rupee numbers and buy labels that can be wrong or misleading in specific situations.** This matters because the user trades real money on these numbers.
  - **A thin test safety net.** The tests exercise 10.6% of the code, and the code the web app depends on most has no tests.

**Fix first. All five are confirmed.**
1. **H1.** The "Abhi lete toh" ("if you buy now") rupee numbers use an old price.
   - Example: ETERNAL showed a loss at stop of −₹104.
   - Buying at the actual price would lose about ₹308.
   - The target had already been passed.
2. **H2.** The "KHARID ZONE" (buy zone) label can appear when results are due within 2 days.
3. **H3.** If NSE's results calendar fails to load, the app says "no results in the next 30 days". It always says this for BSE-only shares.
4. **H4.** If a live quote is missing, yesterday's move is shown as "Aaj" (today). Stop and target are then built from yesterday's price.
5. **H5.** A slower, older answer can overwrite a newer one on screen. The card can then show numbers for a different amount or share.

**Severity count.** Critical 0 · High 5 · Medium 14 · Low 17 · Info 6.

---

## 2. Method, tools and limits

**What was read in full:**
- all 25 Python modules (4,421 lines);
- the browser UI: `app.js`, `index.html`, `style.css`;
- `tests/test_nse.py`;
- `README.md` and `Munimji.bat`.

The 5 `SKILL.md` files were checked by searching them for safety rules only.

**How findings were checked:**
- Every finding was checked against the code.
- The important ones were also reproduced with small probe scripts. The scripts live outside the project, in the session scratchpad. They never write under `C:\Market`, except for the HTTP cache files that the app itself writes when it fetches data.
- Each finding says whether it was **reproduced** (a probe showed it) or **verified by reading** (code only).

**Tools that were not available, and what was done instead.** Nothing was installed.
- **pytest, coverage.py:** not installed. Coverage was measured with a standard-library `sys.monitoring` script instead.
- **bandit, pip-audit:** not installed. There was no automated security scan. Instead:
  - the code was reviewed by hand;
  - the app uses no third-party Python packages, so there is no package list to audit;
  - Python's own version was checked against python.org.
- **ruff, flake8, mypy, pylint:** not installed. There was no lint or type check.
- **Git:** this folder is not a git repository. There is no history to diff and no simple undo.

**Multi-agent run.** A multi-agent review was started and then stopped at the owner's request. Its partial notes were used only as leads; every item below was re-checked directly.

**Disclosure.** Earlier today, before this audit, two things happened:
- An end-to-end CLI run executed `entry check SBIN` and `risk`. These commands always rewrite `trader/entry.json` and `trader/orders.json`. The plan was unchanged and no new order was created.
- At the owner's request, these changes were made: the port moved to 8005, themes were added, a logo was added, and BSE-code search was added.

---

## 3. Stack and architecture

**Stack**
- Python 3.14.6, standard library only.
- Plain HTML, CSS and JavaScript. No framework and no build step.
- No database. User data lives in JSON and CSV files under `trader/`.
- No login. It is a single-user app on the user's own PC, by design.

**Entry points**
- **CLI:** `nse/__main__.py`. Commands: status, analyze, scan, news, entry, plan, backtest, size, risk, ticket, alerts, journal, verify, radar, web.
- **Web:** `nse/web.py`. It is a `ThreadingHTTPServer` on 127.0.0.1:8005 and serves GET requests only. Routes:

| Route | Calls |
| --- | --- |
| `/api/status` | market phase, holidays, config |
| `/api/symbols` | NSE + BSE symbol list |
| `/api/research` | `research.compute`, plus the radar score |
| `/api/intraday` | `research.intraday` |
| `/api/news` | `research.news` |
| `/api/quotes` | Yahoo spark quotes |
| `/api/radar` | Top 5 |
| `/api/radar/refresh` | re-run the Top 5 |
| `/api/quote`, `/api/scan` | **not used by the UI** |

Any other path is served as a static file from `nse/webui`.

**Data flow**
1. Fetching is done by `data.*`, which calls `core.http_get`.
   - `http_get` makes up to 3 tries with a 25-second timeout.
   - Answers are saved as files in `trader/cache`.
   - Cached past-day exchange files never expire.
2. Calculations are done by `ind`, `setups`, `scan` and `backtest`, which call `charges.trade_pnl` for rupee results.
3. Two engines feed the screens:
   - `research.compute` handles one share.
   - `radar` handles the Top 5. It re-ranks the Nifty 500 every 120 seconds in market hours and every 900 seconds otherwise.
4. The JSON goes to `app.js`, which escapes all text with `esc()` before showing it.

**Concurrency**
- The web server runs one thread per request.
- One radar thread runs in the background.
- Thread pools of up to 8 workers each are created by `data.many` (6 for quote batches) and inside `research.compute`.
- The radar lock covers the snapshot and the alert list.

**Trust boundaries**
- **Browser to server:** symbols are cleaned by regex; amounts are only partly checked.
- **External data:** treated as text and escaped in the UI. Links are not checked (finding L5).
- **The user's own config and journal files:** loaded without checking that values are sensible.

---

## 4. Tests and coverage (all of these were actually run)

| Check | Command | Result |
| --- | --- | --- |
| Unit tests | `python -m unittest discover -s tests -v` | **18 / 18 pass** in 0.002 s |
| Unit tests, network blocked | same, with `HTTPS_PROXY=http://127.0.0.1:9` | **18 / 18 pass**: the tests are offline |
| Line coverage | stdlib `sys.monitoring` script, scratchpad `audit\cov.py` | **10.6%** (374 of 3,538 lines) |
| CLI end-to-end, earlier today | 19 commands | all exit code 0; `analyze NOTASHARE123` gave the expected error, exit code 2 |
| API checks, earlier today | 17 GET checks | 200 or 400 as expected; traversal attempts 404 |
| Browser smoke test | headless Chrome over DevTools Protocol | no console errors; no sideways scrolling at 1280 px or 390 px; 3 theme and view combinations |

**Coverage by module.** Import-time lines are included, so the real coverage of function bodies is lower than shown.
- **0%:** `web`, `radar`, `research`, `scan`, `backtest`, `risk`, `journal`, `alerts`, `entry`, `plan`, `verify`, `news`, `ticket`, `analyze`, `live`, `status`, `radar_cli`, `__main__`.
- **Partly covered:** `charges` 87%, `core` 48%, `size` 47%, `setups` 46%, `ind` 34%, `data` 14%.

**What the existing tests do well**
- They are offline and deterministic.
- RSI is checked against StockCharts' published worked example.
- Wilson intervals and EMA are checked against hand-computed values.
- Intraday (MIS) charges, position sizing staying within risk, the stop/target exit rules, and holidays are covered.

**Biggest gaps.** Every number the web app shows uses **delivery (CNC) charges**, `radar.money`, `research.compute` and `radar.score`. **None of these is tested.** The data patching that fills a missing day from the exchange's file is not tested either.

**Pre-existing failures.** No test fails. The functional defects in section 5 are not caught by any test. In Phase 3 they each get a test that fails first, before any fix.

---

## 5. Findings

The severity scale is set for this app: one user on their own PC, public market data, but real money decisions made from the numbers.

Each finding shows:
- where it is in the code;
- how it was checked: **reproduced** (a probe showed it) or **verified by reading** (code only);
- the fix proposed for Phase 4;
- the test to write first.

### High

**H1. "Abhi lete toh" ("if you buy now") numbers use the old trigger price**
- **Where:** `nse/research.py:511-521`, `nse/webui/app.js:465`
- **Checked:** reproduced with real data for ETERNAL on 23 Oct.
  - The setup triggered at 11:10 with a close of ₹309.35. The last price was ₹316.70.
  - The page shows: loss at stop −₹104, profit at target +₹151.
  - The target (₹314.55) was already **below** the current price.
  - Buying at ₹316.70 with the same stop would lose about **₹308**.
  - The engine's own warning, "moved 2.4%: re-plan or skip", never reaches the web page.
- **Fix:**
  - Compute from the current price, or replace the numbers with "Plan purana ho gaya, dobara banao" ("the plan is out of date, make a new one").
  - Show the engine's warnings.
  - Show nothing when the stop is broken or the target is already passed.
- **Test first:** a replay fixture where the price is more than 0.6% past the trigger expects no "buy now" numbers based on the trigger price.

**H2. The buy label can appear with results due within 2 days**
- **Where:** `nse/radar.py:207-208` (results subtract only 30 points), `nse/webui/app.js:60` (the label is decided by the score alone)
- **Checked:** reproduced.
  - A share with strong momentum, an opening-range breakout and results on 26 Oct scored 75.1.
  - Its average expected result was +₹21, so the page shows **KHARID ZONE**.
  - The share card also replaces the engine's own verdict ("RUKO: RESULTS", wait for results) with this label (`app.js:387`).
- **Fix:** results due soon, bad news and trade-to-trade shares must block the buy label outright. Show a results tag on the Top-5 row.
- **Test first:** `score()` plus the label rule with `results_soon` set must never give "buy".

**H3. A failed results calendar is shown as "no results coming"**
- **Where:**
  - `nse/data.py:474-481`: on error, `events_for` returns `None`.
  - `nse/research.py:532-535`: `None` becomes an empty list, with no error flag.
  - `nse/webui/app.js:446`: the page says "Agle 30 din me results / board meeting nahi" ("no results or board meeting in the next 30 days").
- **Checked:** reproduced. With the NSE API forced to fail, the news API returns `events: []` and nothing marks the failure. BSE-only shares **always** get `[]`, because the calendar is never looked up for them.
- **Also:** in `research.guide`, a missing calendar quietly turns off its "RUKO: RESULTS" check (`research.py:372`).
- **Fix:** return `events: null` with an error message. The page should say "Results calendar nahi mila, khud check karo" ("couldn't load the results calendar, check it yourself").
- **Test first:** `news()` with a failing `nse_api` must include an events error.

**H4. A missing live quote shows yesterday's move as "Aaj" (today), and prices come from yesterday's close**
- **Where:**
  - `nse/data.py:128`: quote batches that fail are dropped silently.
  - `nse/radar.py:157-158` and `392-393`: these fall back to the previous close.
- **Checked:** reproduced. `score()` with no quote during market hours gives "Aaj +2.0% upar" ("today up 2.0%"), which is really the previous session's move. Stop, target and quantity are also built from the stale close, and nothing on screen says so.
- **When it happens:** whenever Yahoo refuses or times out on a batch of 20 shares. This becomes more likely with M13.
- **Fix:** pass quote failures along; mark the pick "bhav purana" (old price) or leave it out; never label the previous session as today.
- **Test first:** in market hours, a radar `build()` with no quote must flag the pick as stale.

**H5. An older answer can overwrite a newer one on screen**
- **Where:** `nse/webui/app.js:347-358` (`openShare`) and `97-107` (`pollRadar`). Neither checks whether its answer is still the latest request.
- **Checked:** verified by reading. Not reproduced in a browser.
  - Research takes 1 to 3 seconds.
  - If the amount is changed twice, or two shares are opened quickly, a late older answer replaces the newer one.
  - The card can then show rupee numbers for an amount different from the one in the box.
- **Fix:** give each request a sequence number and ignore late answers.
- **Test first:** in the headless browser, delay the first response; the card must show the second amount.

### Medium

**M1. Any website can reach the app**
- **Where:** `nse/web.py:167-176`. There is no Host or Origin check and no CSRF protection.
- **Checked:** reproduced. Requests with `Host: attacker.example` and `Origin: https://evil.example` both got 200.
- **Risk:**
  - Through DNS rebinding, a web page can read every API answer, including the capital and risk settings.
  - Any page can start a radar refresh or full-index scans. That can get the user's IP rate-limited by NSE or Yahoo.
- **Fix:** accept only `127.0.0.1:port` or `localhost:port` as the host. Refuse cross-site API calls.

**M2. `/api/scan` is unused, unchecked and unlimited**
- **Where:** `nse/web.py:111-127`. The UI never calls it.
- **Checked:** verified by reading.
  - `side` is not checked against a list of allowed values.
  - Each different spelling of an index name or side creates a new cache entry and a new full scan.
  - The in-memory cache is never cleared.
- **Fix:** remove `/api/scan` and `/api/quote`, or limit their inputs and the cache size.

**M3. BSE-only shares are charged NSE's exchange fee**
- **Where:** `nse/charges.py:26`, `nse/core.py:142`
- **Checked:** reproduced.
  - Zerodha's charges page, fetched today, lists BSE groups X, XT, Z and ZP at ₹10,000 per crore (0.1%). SS and ST are ₹1,00,000 per crore. The standard BSE rate is 0.00375%.
  - 1,384 of the app's 1,852 BSE-only shares (75%) are in X, XT, Z or ZP.
  - For a ₹10,000 delivery round trip, the app shows ₹37.59 in charges; the real schedule gives ₹60.46.
- **Fix:** pick the exchange rate by exchange and BSE group, using the group from the bhavcopy.

**M4. Stop and target prices are not valid tick prices**
- **Where:** `nse/setups.py:115,131`, `nse/ticket.py:37-43`
- **Checked:** reproduced.
  - Since 15 Apr 2025, NSE's tick size depends on the price: ₹0.01 below ₹250, ₹0.05 up to ₹1,000, then ₹0.10, ₹0.50, ₹1 and ₹5.
  - In 1,000 sample plans, 68% of the stop and target prices fell between valid ticks.
  - Example: a ₹1,741 share got stop 1727.92 and target 1767.16. Its tick is ₹0.10.
  - Zerodha rejects such orders, so the SL-M stop the ticket says to place "immediately" can fail.
- **Fix:** round to the tick, on the safe side.
- **Test first:** every stop and target is a whole number of ticks.

**M5. A journal date typed as dd-mm-yyyy hides the loss from the daily limits**
- **Where:** `nse/journal.py:45`. The date is stored exactly as typed.
- **Checked:** reproduced in a temporary folder.
  - A logged loss of −₹2,075 was followed immediately by "Today: 0 trades".
  - The risk check would then report the full daily loss room.
- **Fix:** store `parse_date(date).isoformat()`.

**M6. A radar error makes the page throw away all radar data**
- **Where:** `nse/webui/app.js:27`. `api()` treats any `error` key as a failure, and `/api/radar` always includes `error`.
- **Checked:** verified by reading. After a failed radar run:
  - the Top 5 freezes, or stays on "30 second" after a reload;
  - alerts stop updating.
- **Fix:** keep showing the data, plus "aakhri update fail hua HH:MM" ("last update failed at HH:MM").

**M7. One share card shows two different plans**
- **Where:**
  - P&L block: `nse/research.py:333-342`, 5 sessions, ATR (average daily price range) from completed bars only.
  - Plan text and CLI `analyze`: `research.py:299-315`, 10 sessions, ATR including today's unfinished bar.
- **Checked:** verified by reading. The stop, target and holding period differ inside the same card. The CLI and the web app also disagree.
- **Fix:** use one source, `radar.money`, everywhere.

**M8. The "loss at stop" is a best case**
- **Where:** `nse/radar.py:225-233`, `nse/research.py:445-448`
- **Checked:** verified by reading.
  - The number assumes an exact fill at the stop, with no slippage and no overnight gap.
  - The plan text even says to exit when the day *closes* below the stop, which is later and usually lower.
- **Fix:** include slippage. Add "gap me nuksan zyada ho sakta hai" ("losses can be bigger if the price gaps") and show the worst past loss.

**M9. The "2% niyam … (theek)" line ignores the user's own limit**
- **Where:** `nse/research.py:453-458`
- **Checked:** verified by reading.
  - The line says a loss up to 2% of capital (₹2,000) is fine ("theek").
  - The configured `risk_per_trade` is ₹500.
  - The web app never applies `risk_per_trade` or the daily loss limit anywhere.
- **Fix:** compare against `risk_per_trade` from the config.

**M10. "✓ NSE bhavcopy se mila" can appear when nothing was checked**
- **Where:** `nse/data.py:159-165,188-218`, `nse/research.py:155-157`, `nse/webui/app.js:403`
- **Checked:** verified by reading.
  - After 15:30, and before NSE publishes its bhavcopy, a lagging Yahoo bar is filled in from Yahoo's own quote.
  - It is still marked "patched", and the card shows the NSE ✓ (matched with NSE's file).
- **Fix:** record where the filled-in bar came from. Show ✓ only after a real match.

**M11. The statistics look more certain than they are**
- **Where:** `nse/research.py:54-76,276-290`, `nse/radar.py:128-137`
- **Checked:** verified by reading. Three problems:
  - Overlapping 5-day and 10-day windows are counted as separate past cases, so the ranges shown are too narrow.
  - Trades are assumed to start at the signal day's close. The scanner more realistically uses the next day's open.
  - The Top 5 are the best of about 446 noisy scores, so their past odds look better than the stocks deserve. This is the "winner's curse".
- **Fix:** count only non-overlapping cases, enter at the next open, and say this on the page.

**M12. The buy label can rest on 2 past trades**
- **Where:** `nse/webui/app.js:60`, `nse/radar.py:236`
- **Checked:** reproduced. With only 2 past trades, a share scored 91.5 with an expected +₹99, so the page shows "KHARID ZONE".
- **Fix:** require at least 15 past cases before showing the buy label.

**M13. Request volume may get the user's IP blocked**
- **Where:** `nse/core.py:174-213`, `nse/radar.py:353-426`
- **Checked:** estimated from the code; not measured, because the market was closed. In market hours, the radar plus one open tab sends roughly **1,500 to 2,300 requests an hour**, mostly to Yahoo. Each 429 ("too many requests") answer triggers more retries.
- **Fix:** one shared rate limit for all requests, slow down after a 429, and fewer reloads per cycle.

**M14. Live prices can freeze with no warning**
- **Where:** `nse/webui/app.js:237-247`
- **Checked:** verified by reading. When quote polling fails, the old prices stay on screen and the header still says LIVE.
- **Fix:** after repeated failures, or when the quote time is old, show "bhav ruka hua" (prices stopped updating).

### Low

| ID | Finding | Where | Check |
| --- | --- | --- | --- |
| L1 | Two copies of the app can both open port 8005, because Windows allows port reuse. The 8005-8014 fallback never runs, so the browser may reach an old copy. | `web.py:190-196` | reproduced |
| L2 | `write_json` always uses the same temp file name. Two writers at once fail: 18 of 60 writes failed with a permission error. This affects the symbol-list file. | `core.py:102-108` | reproduced |
| L3 | An amount or hours value of "nan" gives a raw 500 error. The radar and intraday amounts are not checked. | `web.py:48-53,133` | reproduced |
| L4 | No security headers (CSP, frame-ancestors, Referrer-Policy). The `Server` header shows the Python version. | `web.py:154-161` | reproduced |
| L5 | News and filing links are not checked to be `https:` before going into `href`. `target=_blank` plus `noopener` limits the damage. | `app.js:447-449` | verified by reading |
| L6 | Fonts load from Google on every page view. This sends a request to Google, and the page stays blank while the request is slow. | `index.html` | verified by reading |
| L7 | The cache never deletes old files (98 MB, 1,394 files). `fundamentals()` puts the current second in its URL, so its cache never hits and every call adds a file. | `core.py:169-200`, `data.py:545-549` | measured |
| L8 | At 15:30 the daily-chart cache time jumps to 1 hour, so a pre-close price can be shown as the day's close for up to an hour. | `data.py:59-63` | verified by reading |
| L9 | Holidays: the built-in fallback covers 2026 only, and the live list is loaded once per process. The Muhurat trading session is not modelled. | `core.py:228-266` | verified by reading |
| L10 | The risk check's daily limits count only journaled (closed) trades. The capital message prints a different number from the one it checks. | `risk.py:37-49` | verified by reading |
| L11 | Alerts carry only HH:MM and survive across days while the server runs. Dismissed alerts come back after a reload. | `radar.py:306-309`, `app.js:207` | verified by reading |
| L12 | The label is decided on the exact score but shows the rounded one, so "NAZAR RAKHO · 75" can sit next to "KHARID ZONE · 75". | `app.js:60,136` | verified by reading |
| L13 | Searching "L&T" opens L&T Finance, not Larsen & Toubro, because search matches word starts. | `app.js:306-319` | verified by reading |
| L14 | A broken `%` sequence in the URL `#` part throws an error and nothing opens. | `app.js:550` | verified by reading |
| L15 | `entry --write` does nothing: `check` always writes `entry.json`. | `entry.py:81` | verified by reading |
| L16 | Python 3.14.6 is three releases behind 3.14.9, a security release of 21 Oct 2026. | python.org | checked online |
| L17 | One corrupt row in `journal.csv` crashes `risk` and `journal` with an unhandled error. Also, the "Pick ke baad ₹" (₹ since the pick) figure is before charges, while the page footer says all amounts are after charges. The "Khabrein" and "Aaj ka intraday" sections load once and show no as-of time. | `journal.py:24-28`, `app.js:282,430` | verified by reading |

### Info (no fix needed now)

- **I1. Security basics are good:**
  - binds to 127.0.0.1 only;
  - no secrets or passwords;
  - HTTPS certificate checks on (no `ssl` overrides anywhere);
  - no `eval`, `exec`, `pickle` or `subprocess`;
  - symbols are URL-encoded before going into outbound requests;
  - all path-traversal attempts get 404. One small quirk: `/index.html::$DATA` serves `index.html` itself, which is harmless;
  - every dynamic text in the UI goes through `esc()`.
- **I2. NSE charges are right.** Intraday and delivery charges match Zerodha's published schedule, checked today. The rupee rounding of STT and stamp duty is not modelled, so totals can differ by ₹1 to ₹2.
- **I3. No memory leak seen.** The working set went from 245 MB to 235 MB over 1.2 hours.
- **I4. README version claim unchecked.** The README says "Python 3.8+". No syntax that needs a newer Python was found, but only 3.14.6 is installed, so this was not tested.
- **I5. Not confirmed: cached BSE HTML.** A BSE HTML page could be cached forever as a bhavcopy. The code would allow it, because any 200 answer is cached and past days never expire, but no such file is in the cache today.
- **I6. Not confirmed: auto square-off time.** The ticket's "auto square-off ~15:25" is not stated on Zerodha's charges page. Confirm it with the broker.
- **Skills.** The `SKILL.md` files forbid asking for passwords, API keys or OTPs, forbid "99% accurate" claims, and say "not investment advice". This is good.

---

## 6. Test strategy for Phase 3

**Seams already available. No new libraries are needed.**
- `core.TRADER` and `core.CACHE` are read when functions run, so tests can point them at a temporary folder with `mock.patch.object`.
- `core.http_get` can be patched to serve recorded files from `tests/fixtures/`.
- The clock can be fixed with the `NSE_NOW` environment variable.
- Holidays can be fixed through `core._holidays`.

**One small code seam is needed.** CLI tests that run the program as a separate process need a `NSE_TRADER_DIR` environment variable, so they never touch the real `trader/`.

**P0: money and data accuracy.** Most of these tests will fail first, on purpose (TDD).
- Delivery (CNC) charges, NSE and BSE by group (M3).
- `radar.money` and `research.pnl` give one consistent plan (M7, M8).
- Stop and target are valid tick prices (M4).
- Journal dates are normalised (M5).
- The intraday "buy now" plan uses the current price (H1).
- The buy label is blocked by results due soon or too few past cases (H2, M12).
- A calendar failure is reported as a failure (H3).
- A missing quote is marked stale (H4).
- `data.daily` patching and the source of the ✓ mark (M10).
- `market_phase` and holidays.

**P1**
- Web handlers on a local server on a random port, with stubbed data. This includes the Host and Origin checks (M1, M2, L3).
- `risk.check_order`.
- `backtest.history` on recorded sessions.
- `scan._evidence`, `radar.profile` and the day-wise statistics (M11).
- CLI smoke tests run as a separate process against a temporary trader folder.

**P2**
- Browser smoke test with headless Chrome. The script exists and should be moved into `tests/ui/`.
- JavaScript tests for `inr`, `sinr`, `callOf`, and request ordering (H5), using Node's built-in `node --test`.

**Coverage target.** 60% overall, and 90% or more for `charges`, `size`, `risk`, `radar.money` and `journal`. Measure it with the standard-library coverage script, kept in the repo.

**Regression set to run after every change**
- all unit tests;
- the CLI smoke script;
- the API probe script;
- the browser smoke test.

---

## 7. Recommended phases

**Phase 2: review and approval (now).** The owner approves or rejects each item. Questions to decide:
1. May I run `git init` and make a first commit, so every later change can be undone?
2. Should the buy label be blocked completely by results due soon (H2)? Or should it only show a warning?
3. Remove the unused `/api/scan` and `/api/quote` (M2)?

**Phase 3: testing foundation. No change to app behaviour.**
1. Git safety net (if approved).
2. Test seams: the trader-folder environment variable and a fixture loader.
3. Write the P0 tests. They are **expected to fail** until Phase 4.
4. Add the coverage script and the browser smoke test to the repo.
5. Run the full regression set and record a baseline.

**Phase 4: fixes, one at a time.** For each one: write a failing test, make the smallest fix, then run the full regression set.

| Step | Fix |
| --- | --- |
| 1 | H1 "buy now" numbers |
| 2 | H2 and M12, buy-label rules |
| 3 | H3 results calendar failure |
| 4 | H4 stale quote |
| 5 | M5 journal date |
| 6 | M4 tick prices |
| 7 | M3 BSE charges |
| 8 | H5 request order |
| 9 | M6 radar error |
| 10 | M10 ✓ source |
| 11 | M7, M8, M9 one consistent plan |
| 12 | M1, M2, L4 web hardening |
| 13 | M13 rate limit |
| 14 | The Low items, in order |

**Phase 5: ongoing.** For every new feature:
1. Write a short impact note covering modules, APIs, data files, security and backward compatibility.
2. Write the acceptance tests first.
3. Implement.
4. Run the regression set.
5. Update this report.

---

## 8. Commands run in Phase 1

All of these are read-only on `C:\Market`, except that the app writes HTTP cache files when it fetches data.

**Tests and coverage**
- `python -m unittest discover -s tests -q`, once normally and once with a dead proxy (network blocked)
- `python -I <scratchpad>\audit\cov.py C:\Market` (standard-library coverage)
- `node --check nse/webui/app.js`
- `node <scratchpad>\shots\shots.mjs ...`: headless Chrome, which records console errors and checks for sideways scrolling

**Live app probes, `curl` against http://127.0.0.1:8005**
- Host and Origin headers
- response headers
- path traversal (9 variants)
- bad numbers (`nan`, negative, zero)

**Probe scripts in `<scratchpad>\audit\self\`**
- `probe1.py`: port reuse, radar labels, missing quote, `write_json` race
- `probe2.py`: cache contents, calendar failure, ticks, journal date, delivery (CNC) example
- `probe3.py`: the intraday "buy now" numbers (ETERNAL)
- `probe4.py`: BSE group mix and charges

**Process and cache checks (PowerShell)**
- `Get-Process` and `Get-NetTCPConnection` on the server process (memory, threads)
- `Get-ChildItem trader\cache` (cache size per day)

**Online checks**
- zerodha.com/charges (charges)
- web search: NSE tick-size bands
- web search: python.org 3.14 releases

**Not run, and why**
- No security scanner, linter or type checker: none is installed, and installing one needs approval.
- No live-market run: Saturday, NSE closed.
- No Python 3.8 run: only 3.14.6 is installed.

**Sources checked online**
- [Zerodha charges](https://zerodha.com/charges)
- [Zerodha bulletin: NSE tick-size revision from 15 Apr 2025](https://zerodha.com/marketintel/bulletin/408151/revision-in-tick-size-for-nse-derivatives-and-cash-segment-from-april-15-2025)
- [Fyers: tick-size revision](https://fyers.in/notice-board/tick-size-revision-for-nse-derivatives-cash-segment-effective-april-15-2025/)
- [Python 3.14.9](https://www.python.org/downloads/release/python-3149/)
- [Python 3.14.8](https://www.python.org/downloads/release/python-3148/)

---

## 9. Phases 2 to 4 log (24 Oct 2026)

### Owner's decisions (Phase 2)

| Question | Decision |
| --- | --- |
| Git backup | **No git.** As a stand-in, copies of every file that would change were saved outside the project, in the session scratchpad (`backup-before-phase3`). That folder is temporary. |
| Buy label when results are close (H2) | **Warning only.** The label stays; a red warning is added. |
| Unused `/api/scan` and `/api/quote` | **Remove them.** |
| Scope | **The 5 High findings first.** The Medium findings come later. |

### How each fix was made (TDD)

1. **Tests first.** All new tests were written before any code changed.
2. **Red.** They failed for the expected reasons:

| Test | Failure before the fix |
| --- | --- |
| H1, Python | `309.35 != 312.0` |
| H2, Python | `None != '26 Oct'` |
| H3, Python | `[] is not None` |
| H4, Python | `['Aaj +2.0% upar'] != []` |
| API removal, Python | `400 != 404` |
| H5, browser | the card showed AAA when BBB was opened last |
| H5, browser | the card said 500 shares when the amount typed last was ₹20,000 |

   This **reproduced H5 in a real browser**. In the audit it had only been confirmed by reading the code.
3. **Fix, one at a time.** After each fix the full set was run: the Python tests, the browser tests and a JavaScript syntax check.

### Status after Phase 4

| ID | Status | What changed |
| --- | --- | --- |
| H1 | **Fixed** | See below. |
| H2 | **Fixed (warning only)** | See below. |
| H3 | **Fixed** | See below. |
| H4 | **Fixed** | See below. |
| H5 | **Fixed** | See below. |
| M2 | **Fixed** | `/api/scan` and `/api/quote` were removed, and the `scan` import in `web.py` with them. |

**H1. Intraday "buy now" plan**
- `research.intraday` now prices "Abhi lete toh" ("if you buy now") at the current price: stop at the range middle, target 2R from the current price.
- It gives a reason and **no rupee numbers** when any of these is true:
  - the market is closed;
  - the entry window has passed;
  - the stop is broken;
  - the target is already passed.
- The web page names the price the plan uses, for example "Abhi ₹312.00 par lete toh". It also shows the engine's own "moved since the trigger" warning.

**H2. Results close**
- The radar marks each pick that has results today or in the next **2 trading sessions**.
- This used to be 2 calendar days, which missed Monday's results when checked on a Friday.
- The Top-5 row shows "⚠ Results 26 Oct: pehle se daav jua jaisa" ("a bet before results is a gamble"). `python -m nse radar` prints the same warning.

**H3. Failed results calendar**
- When the calendar fails, the news API returns `events: null` with a message. Its message for BSE-only shares says to check on bseindia.com.
- The share card shows the engine's warnings, including "Results calendar nahi mila" ("results calendar not found").
- The guide adds the same point.
- The page no longer says "no results in the next 30 days" when it simply doesn't know.

**H4. Missing live quote**
- In market hours, a pick with no live quote is flagged `stale` and shows "⚠ Live bhav nahi mila" ("no live price"). The CLI prints the same warning.
- Its score has no "Aaj" (today) points and its text has no "Aaj" line.
- Rules that depend on today's move are skipped for that pick.

**H5. Older answer overwriting a newer one**
- The share card and the Top-5 board now accept only the newest answer.
- Closing the card also cancels an answer that is still on its way.

### Files changed

**Application code**

| File | Change |
| --- | --- |
| `nse/research.py` | H1 (`intraday`); H3 (`compute` warnings and events, `guide` point, `news` events and error) |
| `nse/radar.py` | H2 (results flag, 2-session window); H4 (`score` without a live quote, `stale` flag) |
| `nse/radar_cli.py` | Results and no-quote warnings in the terminal |
| `nse/web.py` | Removed `/api/scan` and `/api/quote`; corrected the docstring |
| `nse/webui/app.js` | H1 page text and warnings; H2 and H4 row warnings; H3 news and card warnings; H5 request ordering |
| `nse/webui/style.css` | Two new styles: `.warn-line` and `.res-warn` |

**New test files**

| File | What it holds |
| --- | --- |
| `tests/support.py` | Isolation helper: temporary trader folder, no network, fixed clock, sample bars |
| `tests/test_high_fixes.py` | 12 tests |
| `tests/ui/ui_test.mjs` | 9 browser checks, run offline in headless Chrome against a stub API |
| `tests/coverage_report.py` | Standard-library coverage, without coverage.py |

**User data.** Not touched. `trader/config.json`, `plan.json`, `orders.json` and `entry.json` have the same contents and timestamps as before Phase 3.

### Tests run, and results

| Check | Command | Result |
| --- | --- | --- |
| Python tests | `python -m unittest discover -s tests` | **30 / 30 OK**: 18 old and 12 new |
| Browser tests | `node tests/ui/ui_test.mjs` | **9 / 9 passed**, no page errors |
| Coverage | `python tests/coverage_report.py` | **29.5%**, up from 10.6% |
| Live API, after restarting the app | `curl` on 10 routes | All 200. `/api/scan` and `/api/quote` return 404. |
| CLI, read-only commands | status, news, verify, scan daily, scan orb, plan, backtest, size, ticket, alerts list, journal stats, radar, and `research.compute` | All exit code 0 |
| Browser smoke, live app | `shots.mjs` | No console errors, no sideways scrolling |

**Coverage by module.** Radar 0% to 60.9%, research 0% to 33.9%, web 0% to 40.3%.

**What the live checks showed**
- The ETERNAL intraday route now says "Market abhi band hai … nayi entry nahi" ("market is closed … no new entry"), with no buy-now numbers. It is Saturday.
- The BSE-only news route returns the bseindia.com message.
- The BSE code `500325` opens RELIANCE.

**Not run**
- No live-market session, because it is Saturday. H1's time rules and H4's missing-quote path were tested with a fixed clock and stubbed data instead.
- The commands that write user files (`analyze`, `entry check`, `risk`) were left out of the regression set on purpose.

### Behaviour changes the owner will notice

**On the web page**
- The intraday "Abhi lete toh" line names its price, or says why there is no buy-now plan.
- Top-5 rows can show a red results line, or a red "no live price" line.
- The news section and the share card say plainly when the results calendar could not be read.

**In the rankings.** Over weekends and before holidays, more shares get the −30 results points, because the window now counts trading sessions. This is deliberate: results on the next session were being missed. It can change the Top-5 order on Fridays.

### What is still open

- **Medium:** M1, M3 to M14. The recommended order is:
  1. M5, journal date
  2. M4, tick prices
  3. M3, BSE charges
  4. M6, radar error
  5. M10, ✓ source
  6. M7 to M9, one consistent plan
  7. M1 and L4, web hardening
  8. M13, rate limit
  9. M11, M12 and M14
- **Low:** L1 to L17.
- **Backups.** There is no git, so the only way back is the scratchpad backup or these change notes. Approving `git init` would make undoing easy.

---

## 10. Medium round 1 (24 Oct 2026): M5, M4, M3

The owner approved: "1 number vala kar do", which means the recommended first three Medium fixes. The same TDD steps were followed. A backup of the changed files is in the scratchpad folder `backup-before-medium`.

### Red: 7 new tests in `tests/test_medium_fixes.py`, all failing for the expected reasons

| Fix | How the test failed before the fix |
| --- | --- |
| M5 | The date was stored as `'24-10-2026'` instead of `'2026-10-24'`. An old dd-mm-yyyy row counted as 0 trades for the day. |
| M4 | `core.to_tick` did not exist yet. Stop and target came out as 593.23 / 644.74 for a ₹610 share, and 1707.667 / 1807.666 in `radar.money`: none of them valid tick prices. |
| M3 | `charges.for_bse` did not exist yet. Research charged a BSE X-group share ₹22.70 too little. |

### What changed

| ID | Status | File | Change |
| --- | --- | --- | --- |
| M5 | **Fixed** | `nse/journal.py` | `journal add --date` is stored as ISO (`2026-10-24`). A date that can't be read is now a clear error. Old rows typed as dd-mm-yyyy are read correctly, so they count towards the daily loss limit and the trade count. |
| M4 | **Fixed** | `nse/core.py` | New `tick_size()` and `to_tick()` use NSE's tick bands in force since 15 Apr 2025. BSE prices use at least ₹0.05. |
| M4 | | `nse/setups.py` | Plan and ticket stops are rounded away from the entry. Targets are rounded towards it, so they fill first. |
| M4 | | `nse/radar.py` | Top-5 stop and target are tick prices. |
| M4 | | `nse/research.py` | The card's plan text and the intraday buy-now plan use tick prices. |
| M3 | **Fixed** | `nse/charges.py` | New `for_bse(rates, group)`. |
| M3 | | `nse/core.py` | BSE rates added to the default charges: X, XT, Z and ZP 0.1%; SS and ST 1%; M, MT, TS and MS 0.00275%; others 0.00375%. They were checked on zerodha.com/charges today. |
| M3 | | `nse/research.py` | A BSE-only share uses its group's rate. If the group is unknown, a warning is shown. |

**Note on the tick rule.** NSE sets each share's tick from the previous month's close. The app uses the band of a price 20% higher than today's. A coarser tick is always valid in a finer band, so the price stays valid unless the share has fallen more than about 40% since last month's close.

### Green

| Check | Result |
| --- | --- |
| Python tests | **37 / 37 OK** |
| Browser tests | **9 / 9** |
| JavaScript syntax | OK |
| Coverage | **40.4%**, up from 29.5%. `charges` 97.6%, `research` 80.4%, `radar` 65.9%, `journal` 57.0%. |

### Live checks, after restarting the app

- **BSE-only, group X:** INDIAHOMES.BO has 372 shares at ₹26.86. Its loss at stop is now −₹639.48, against −₹617.29 at the NSE rate. The difference is ₹22.19 of real BSE fees. Stop and target are valid tick prices.
- **NSE shares:**
  - TCS: stop ₹2,454.00, target ₹2,681.80.
  - Top 5: all stops and targets are valid tick prices. For example, CHENNPETRO's stop went from ₹1,392.49 to ₹1,392.40, and its target from ₹1,641.82 to ₹1,641.80.
- **CLI:** `plan SBIN` shows stop ₹967.20 and target ₹979.60. `status`, `backtest`, `size`, `ticket`, `alerts list` and `journal stats` all exit with code 0.
- **Browser smoke test on the live app:** no console errors.
- **User files:** `trader/config.json`, `plan.json`, `orders.json` and `entry.json` are unchanged, checked by md5. No `journal.csv` was created; the tests use a temporary folder.

**Noticeable change.** Because targets are rounded down to a tick, reward:risk can be a little under 2.00, for example 1.99 for SBIN. This is still above the 1.5 minimum.

### Still open

- **Medium:** M1, M6 to M14. The suggested order is:
  1. M6, radar error
  2. M10, ✓ source
  3. M7 to M9, one consistent plan
  4. M1 and L4, web hardening
  5. M13, rate limit
  6. M11, M12 and M14
- **Low:** L1 to L17.
- **Gap left by this round:** the journal still charges every trade at NSE rates, because it has no exchange field. A BSE trade logged in the journal would show slightly lower charges.


---

## 11. Round 3 (24 Oct 2026): the remaining Medium and Low findings

The owner asked: "abhi jo ho sake utni end to end chote mote sab solve kar ke do abhi" ("fix everything you can now, end to end"). Same TDD steps as before. A backup is in the scratchpad folder `backup-before-round3`.

### Red: new tests that failed first

| Where | What failed |
| --- | --- |
| `tests/test_web.py`, 6 tests | `web.make_server` did not exist yet |
| `tests/test_round3.py`, 21 tests | Missing helpers: `_Gate`, `prune_cache`, `_spaced`, `_holidays_day`, the `slip_pct` argument. A damaged journal row crashed the code. Wrong values: TTL, URL, capital message, alerts, patch source, history count, links, plan text. |
| `tests/ui/ui_test.mjs`, 12 new checks | The page did not yet show what each check expects |

Every failure was for the reason its test describes.

**Two of my own test mistakes, corrected before any code fix:**
- the mock for a 429 answer returned the error instead of raising it;
- a 7-second check was too strict by microseconds.

**One deliberate test update.** The M3 BSE-charges test now uses the new fills, because M8 adds slippage to the loss at stop.

### Status

**Medium**

| ID | Status | What changed |
| --- | --- | --- |
| M1 | **Fixed** | Any request with a Host other than `127.0.0.1:port` or `localhost:port` is refused (403). This blocks DNS rebinding. API calls from another website are also refused (403), detected by `Sec-Fetch-Site` and `Origin`. |
| M6 | **Fixed** | A radar error no longer throws the board away. The last Top 5 stays on screen, with "⚠ Naya hisaab fail hua: dikh rahi list HH:MM ki hai" ("the new calculation failed; this list is from HH:MM"). |
| M7 | **Fixed** | One plan, `r["pnl"]`, now drives the card, the plan text and `analyze`: the same stop, target, 5 sessions and odds. `estimate.swing` was removed. |
| M8 | **Fixed** | The loss at stop includes slippage on the buy and on the stop. The worst past case at this size is shown ("sabse bura", worst case). The plan text says to place the stop-loss order right after buying, and that a gap can cost more. |
| M9 | **Fixed** | The plan text checks your own `risk_per_trade` (₹500) instead of a fixed 2% of capital. |
| M10 | **Fixed** | A bar that was filled in records where it came from (`patched_from`). The ✓ appears only for a real exchange match or an exchange file. A bar from Yahoo's own quote says "Exchange ki file abhi nahi aayi" ("the exchange file is not out yet"). |
| M11 | **Fixed** | Past trades now enter at the **next session's open**. "Days like today" counts only windows that don't overlap, in both the research card and the radar. The thresholds were adjusted to match. The page now says that the Top 5 are the best of about 450 shares, so their past odds can look better than they are. |
| M12 | **Fixed** | "KHARID ZONE" needs at least 15 past trades. |
| M13 | **Partly fixed** | Requests to each host are spaced out. A 429 answer pauses that host for every thread. The radar still sends as many requests per cycle as before. |
| M14 | **Fixed** | If live quotes fail twice in market hours, the header shows "BHAV RUKA HUA" ("prices stopped updating") instead of LIVE. |

**Low**

| ID | Status | What changed |
| --- | --- | --- |
| L1 | **Fixed** | On Windows a second copy can no longer share port 8005, so it moves to 8006. Restarting the app still gets 8005 back; checked. |
| L2 | **Fixed** | Each writer uses its own temp file, and replacing a busy file is retried. If writing the cache fails, the download is still used. |
| L3 | **Fixed** | `amount` must be from 1 to 1,000,000,000 and `hours` from 1 to 720. Bad values get a clear 400 answer, never a raw Python error. |
| L4 | **Fixed** | New response headers: Content-Security-Policy, X-Frame-Options DENY, Referrer-Policy no-referrer. The Server header no longer shows the Python version. The inline script moved to `webui/theme.js`. |
| L5 | **Fixed** | Only http(s) links are passed on to the page, and only those are made clickable. |
| L6 | **Partly fixed** | Fonts are added by `theme.js`, so a slow Google no longer blocks the page. The fonts still come from Google. |
| L7 | **Fixed** | Cache files older than 14 days are deleted when the web app starts. `fundamentals()` uses one URL per day, so its cache now works. |
| L8 | **Fixed** | From 15:30 to 16:30 on a trading day, the cache refreshes every 5 minutes, so the official close shows soon. |
| L9 | **Mostly fixed** | The holiday list reloads once a day in memory. Muhurat trading is still not modelled. |
| L10 | **Fixed** | The risk check says that open positions are not counted, and the capital message shows the capital it actually checked. |
| L11 | **Fixed** | Alerts carry their date, and only today's are shown. A closed alert stays closed after a page reload. |
| L12 | **Fixed** | The label uses the rounded score that is shown next to it. |
| L13 | **Fixed** | Searching "L&T" opens Larsen & Toubro (LT). |
| L14 | **Fixed** | A broken `#` link no longer throws an error. |
| L15 | **Fixed** | Removed the `entry --write` flag, which did nothing. |
| L16 | **Open (your action)** | Update Python to 3.14.9. |
| L17 | **Fixed** | A damaged `journal.csv` line is skipped with a message naming the line. "Pick ke baad" says "charges se pehle" ("before charges"). The news and intraday sections show their time and reload when reopened after 5 minutes. |
| I5 | **Fixed** | A web page received instead of a bhavcopy is removed from the cache. |

### Files changed

| Group | Files |
| --- | --- |
| Engine | `nse/core.py`, `nse/data.py`, `nse/research.py`, `nse/radar.py`, `nse/web.py`, `nse/analyze.py`, `nse/journal.py`, `nse/risk.py`, `nse/__main__.py` |
| Web page | `nse/webui/app.js`, `nse/webui/index.html`, `nse/webui/style.css`, and the new `nse/webui/theme.js` |
| New tests | `tests/test_web.py`, `tests/test_round3.py`, `tests/ui/live_smoke.mjs`, which tests the running app |
| Changed tests | `tests/ui/ui_test.mjs` (12 checks added); `tests/test_medium_fixes.py` (the M3 formula, as noted above) |

### Results

| Check | Result |
| --- | --- |
| Python tests | **64 / 64 OK** |
| Browser tests, offline stub | **21 / 21** |
| Live smoke test on the running app | **6 / 6**: page, Top 5, TCS card, news, intraday, and no console errors or CSP blocks |
| Live safety | Foreign Host 403. Cross-site API 403. Own page 200. `amount=nan` gives 400 with a plain message. A second copy is refused port 8005. |
| CLI, 12 read-only commands | All exit code 0 |
| Coverage | **49.3%**. It was 10.6% at the audit. |
| User files | `trader/config.json`, `plan.json`, `orders.json` and `entry.json` are unchanged (md5). No journal or alerts file was created. |

### Changes the owner will notice

- **A slightly bigger loss at stop**, from 0.05% slippage on each fill. Example: TECHM −₹314, was −₹305.
- **Different past odds and smaller "purane mauke" counts.** Entries are now at the next open and overlapping days are no longer counted twice. The odds are more honest, and usually less flattering.
- **Fewer "KHARID ZONE" labels.** It now needs at least 15 past trades.
- **The plan text** says "Aapki had: ₹500 …" ("your limit: ₹500 …") instead of the "2% niyam" (2% rule).
- **A new footer line** about the Top-5 selection and about gap risk.
- **Other websites can no longer call the app's API.** Opening the app normally works as before.

### Still open

- **L16:** update Python (your action).
- **M13:** the radar's number of requests per cycle is the same as before.
- **L6:** the fonts still come from Google.
- **L9:** Muhurat trading is not modelled.
- **I6:** the auto square-off time is not confirmed.
- **Journal:** trades are always charged at NSE rates, because the journal has no exchange field.
