// Browser tests for the Munimji page (H1-H5 in reports/phase1-audit.md).
// The real nse/webui files run in headless Chrome against a small stub API, fully offline:
// no Python server, no market data, nothing written to trader/.
// Run from C:\Market:  node tests/ui/ui_test.mjs
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const UI = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "nse", "webui");
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find((p) => p && existsSync(p));
if (!CHROME) {
  console.log("SKIPPED: Chrome or Edge not found (set CHROME to its path)");
  process.exit(0);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- stub API answers
function pick(symbol, extra) {
  return Object.assign({
    symbol, name: symbol + " Ltd", score: 60, why: [[5, "Trend upar"]], price: 100, chg_pct: 0.5, atr: 3, atr_pct: 3,
    trade: { n: 30, stop_pct: 30, target_pct: 40, avg_r: 0.2 }, days: {}, basis: "same", setups: [], rsi: 55,
    turnover_cr: 50, since: null, filings: [],
    money: { qty: 100, invested: 10000, stop: 97, target: 106, loss: -320, profit: 580, expected: 50, daywise: [] },
  }, extra);
}

function radarAnswer(picks) {
  return { busy: false, error: null, alerts: [], next_in: 100, index: "nifty500", updated: "23 Oct 13:00:00",
    phase: "open", note: "", universe: picks.length, regime: { down: false, up: true },
    nifty: { price: 22600, chg_pct: 0.3 }, picks, skipped_price: 0 };
}

function researchAnswer(sym, amount) {
  const price = 100, qty = Math.floor(amount / price);
  return {
    symbol: sym, name: sym + " Ltd", exchange: "NSE", warnings: [], events: [], fundamentals: [],
    price: { last: price, prev_close: 99, change_pct: 1.01, live: true },
    verify: { match: null, source: "NSE bhavcopy" },
    guide: { verdict: "NEUTRAL / INTEZAAR", color: "grey", headline: "Saaf disha nahi hai.", points: ["Lambi muddat."],
      plan: ["Plan."], rules: ["Usool."] },
    pnl: { qty, invested: qty * price, stop: 97, target: 106, loss: -3 * qty - 20, profit: 6 * qty - 20, expected: 10,
      hold: 5, trade: { n: 30, stop_pct: 30, target_pct: 40 }, daywise: [{ day: 1, med: 5, p25: -10, p75: 20, up: 55 }] },
    radar: { score: 60, why: [[5, "Trend upar"], [-3, "Rukawat paas"]] },
    trend: { score: 1, reasons: [{ s: 1, t: "200-din average ke upar" }] },
    chart: { c: [95, 96, 97, 98, 99, 100] },
  };
}

const S = {};   // the scenario of the test that is running
function reset() {
  Object.assign(S, {
    researchDelay: () => 50,
    research: researchAnswer,
    radar: radarAnswer([]),
    news: { symbol: "AAA", events: [], filings: [], headlines: [] },
    newsCount: 0,
    intraday: null,
    symbols: [{ s: "AAA", n: "Aaa Ltd", ex: "NSE", bse: "" }, { s: "BBB", n: "Bbb Ltd", ex: "NSE", bse: "" }],
    quotes: {},
    quotesFail: false,
  });
}

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml" };
const server = createServer(async (req, res) => {
  const u = new URL(req.url, "http://stub");
  const json = (o) => { res.writeHead(200, { "Content-Type": "application/json" }); res.end(JSON.stringify(o)); };
  switch (u.pathname) {
    case "/api/status":
      return json({ phase: "open", note: "Market open", now: "Fri 23 Oct 2026, 13:00 IST", holidays: [],
        capital: 100000, risk_per_trade: 500 });
    case "/api/symbols": return json(S.symbols);
    case "/api/radar": return json(S.radar);
    case "/api/quotes":
      if (S.quotesFail) {
        res.writeHead(500, { "Content-Type": "application/json" });
        return res.end(JSON.stringify({ error: "Yahoo did not answer" }));
      }
      return json(S.quotes);
    case "/api/news":
      S.newsCount++;
      return json(S.news);
    case "/api/intraday": return json(S.intraday);
    case "/api/research": {
      const sym = u.searchParams.get("s"), amount = Number(u.searchParams.get("amount"));
      await sleep(S.researchDelay(sym, amount));
      return json(S.research(sym, amount));
    }
  }
  const name = u.pathname === "/" ? "index.html" : u.pathname.slice(1);
  const ext = name.slice(name.lastIndexOf("."));
  if (name.includes("..") || !TYPES[ext] || !existsSync(join(UI, name))) {
    res.writeHead(404);
    return res.end("not found");
  }
  res.writeHead(200, { "Content-Type": TYPES[ext] });
  res.end(readFileSync(join(UI, name)));
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const BASE = "http://127.0.0.1:" + server.address().port;

// ---------------------------------------------------------------- headless Chrome over the DevTools protocol
const PORT = 9300 + Math.floor(Math.random() * 600);
const profile = mkdtempSync(join(tmpdir(), "munimji-ui-"));
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--disable-extensions", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
let tab;
for (let i = 0; i < 100 && !tab; i++) {
  try { tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json(); }
  catch (e) { await sleep(100); }
}
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let seq = 0;
const pending = new Map();
const pageErrors = [];
ws.onmessage = (m) => {
  const j = JSON.parse(m.data);
  if (j.id && pending.has(j.id)) { pending.get(j.id)(j); pending.delete(j.id); }
  else if (j.method === "Runtime.exceptionThrown") {
    const d = j.params.exceptionDetails;
    pageErrors.push((d.exception && d.exception.description) || d.text);
  }
};
const send = (method, params = {}) => new Promise((r) => {
  const id = ++seq;
  pending.set(id, r);
  ws.send(JSON.stringify({ id, method, params }));
});
const js = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true });
  return r.result && r.result.result ? r.result.result.value : undefined;
};
async function until(expr, ms = 6000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (await js(expr)) return true;
    await sleep(100);
  }
  return false;
}
const shown = (sel) => js(`(() => { const el = document.querySelector(${JSON.stringify(sel)}); return el ? el.innerText : "" })()`);

await send("Page.enable");
await send("Runtime.enable");
await send("Network.enable");
await send("Network.setBlockedURLs", { urls: ["*fonts.googleapis.com*", "*fonts.gstatic.com*"] });
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });

let nav = 0;
async function load(hash = "") {
  await js("try { localStorage.clear() } catch (e) {} 1");
  await send("Page.navigate", { url: `${BASE}/?n=${++nav}${hash ? "#" + hash : ""}` });
  await until("document.readyState === 'complete' && typeof openShare === 'function'");
}
async function searchFor(sym) {
  await until("SYMS.length > 0");
  await js(`(() => { const q = document.querySelector("#q"); q.value = ${JSON.stringify(sym)};
    q.dispatchEvent(new Event("input"));
    q.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); return 1 })()`);
}
async function setAmount(v) {
  await js(`(() => { const a = document.querySelector("#amount"); a.value = "${v}";
    a.dispatchEvent(new Event("change")); return 1 })()`);
}
async function openSection(kind, busyWord) {
  const sel = `#mine details[data-lazy=${kind}]`;
  await until(`!!document.querySelector("${sel}")`);
  await js(`(() => { document.querySelector("${sel}").open = true; return 1 })()`);
  await until(`!document.querySelector("${sel} .body").innerText.includes("${busyWord}")`);
  return shown(`${sel} .body`);
}

// ---------------------------------------------------------------- tests
const results = [];
async function test(name, fn) {
  reset();
  try {
    await fn();
    results.push(true);
    console.log("ok    " + name);
  } catch (e) {
    results.push(false);
    console.log("FAIL  " + name + "\n      " + e.message.replace(/\s+/g, " ").slice(0, 300));
  }
}
function expect(cond, msg) { if (!cond) throw new Error(msg); }

await test("H5 a slow earlier share never replaces the share opened after it", async () => {
  S.researchDelay = (sym) => (sym === "AAA" ? 1500 : 50);
  await load("AAA");
  await until("!!document.querySelector('#mine .loading')");
  await searchFor("BBB");
  await sleep(2200);
  const sym = await shown("#mine .mine-top .sym");
  expect(sym === "BBB", `the card shows ${sym || "nothing"}, expected BBB`);
});

await test("H5 the card always matches the amount typed last", async () => {
  S.researchDelay = (sym, amount) => (amount === 50000 ? 1500 : 50);
  await load("AAA");
  await until("!!document.querySelector('#mine .pl-odds .mid')");
  await setAmount(50000);
  await sleep(200);
  await setAmount(20000);
  await sleep(2200);
  const mid = await shown("#mine .pl-odds .mid");
  expect(mid.startsWith("200 share"), `the card says "${mid}", expected 200 share for Rs 20,000`);
});

await test("H1 intraday explains why there is no buy-now plan", async () => {
  S.intraday = { symbol: "AAA", status: { status: "triggered", day: "2026-10-23" }, today_plan: null,
    today_note: "Bhav 316.70 target 314.55 paar kar chuka: ab peechha mat karo.", history: null,
    lines: ["TRIGGERED at the 11:10 bar.",
      "! It has moved 2.4% since: chasing worsens your stop distance. Re-plan from the current price or skip."] };
  await load("AAA");
  const t = await openSection("intra", "padh rahe");
  expect(t.includes("target 314.55 paar"), "the reason is not shown: " + t);
  expect(t.includes("moved 2.4%"), "the engine's warning is not shown: " + t);
  expect(!t.includes("Abhi lete toh"), "a buy-now plan is still shown: " + t);
});

await test("H1 a buy-now plan names the price it is based on", async () => {
  S.intraday = { symbol: "AAA", status: { status: "triggered", day: "2026-10-23" }, lines: [], history: null,
    today_plan: { entry: 312.0, stop: 306.75, target: 322.5, qty: 32, loss: -184.2, profit: 312.5,
      trigger_entry: 309.35, moved_pct: 0.86 } };
  await load("AAA");
  const t = await openSection("intra", "padh rahe");
  expect(t.includes("312.00 par"), "the price the plan uses is not named: " + t);
});

await test("H2 a Top-5 row warns when results are close", async () => {
  S.radar = radarAnswer([pick("AAA", { score: 80, results: "26 Oct" }), pick("BBB")]);
  await load();
  await until("document.querySelectorAll('#rows .row').length === 2");
  const a = await shown('#rows .row[data-sym="AAA"] .row-main');
  const b = await shown('#rows .row[data-sym="BBB"] .row-main');
  expect(/results 26 oct/i.test(a), "no results warning on the row: " + a);
  expect(!/results/i.test(b), "a results warning on the wrong row: " + b);
});

await test("H3 news says the results calendar failed, never 'no results'", async () => {
  S.news = { symbol: "AAA", events: null, filings: [], headlines: [],
    events_error: "NSE ka results calendar abhi nahi mila. Results ki taareekh khud check karo." };
  await load("AAA");
  const t = await openSection("news", "la rahe");
  expect(t.includes("results calendar abhi nahi mila"), "the failure is not shown: " + t);
  expect(!t.includes("Agle 30 din me results"), "still claims there are no results: " + t);
});

await test("H3 the share card shows the engine's warnings", async () => {
  S.research = (sym, amount) => Object.assign(researchAnswer(sym, amount), { events: null,
    warnings: ["NSE results calendar nahi mila: results ki taareekh khud check karo."] });
  await load("AAA");
  await until("!!document.querySelector('#mine .mine-card')");
  const t = await shown("#mine .mine-card");
  expect(/results calendar nahi mila/i.test(t), "the warning is not on the card: " + t);
});

await test("H4 a Top-5 row says when the live price is missing", async () => {
  S.radar = radarAnswer([pick("AAA"), pick("BBB", { stale: true, chg_pct: null })]);
  await load();
  await until("document.querySelectorAll('#rows .row').length === 2");
  const b = await shown('#rows .row[data-sym="BBB"] .row-main');
  const a = await shown('#rows .row[data-sym="AAA"] .row-main');
  expect(/live bhav nahi mila/i.test(b), "no missing-price warning: " + b);
  expect(!/live bhav nahi mila/i.test(a), "the warning is on the wrong row: " + a);
});

// ---------------------------------------------------------------- round 3: Medium and Low findings
const rowCount = (n) => until(`document.querySelectorAll('#rows .row').length === ${n}`);

await test("M6 a radar error keeps the last Top 5 on screen and says so", async () => {
  S.radar = Object.assign(radarAnswer([pick("AAA")]), { error: "NSEError: NSE website refused event-calendar (HTTP 403)" });
  await load();
  await rowCount(1);
  const rows = await js("document.querySelectorAll('#rows .row').length");
  const upd = await shown("#upd");
  expect(rows === 1, "the Top 5 was thrown away");
  expect(/fail/i.test(upd), "the failed update is not mentioned: " + upd);
});

await test("M8 the worst past case is shown next to the stop loss", async () => {
  S.radar = radarAnswer([pick("AAA", { money: Object.assign({}, pick("x").money, { worst: -700 }) })]);
  await load();
  await rowCount(1);
  const t = await shown('#rows .row[data-sym="AAA"] .pl-odds');
  expect(/sabse bura/i.test(t) && t.includes("700"), "the worst case is not shown: " + t);
});

await test("M10 no NSE tick mark when the price came from Yahoo's own quote", async () => {
  S.research = (sym, amount) => Object.assign(researchAnswer(sym, amount),
    { verify: { match: null, source: "NSE bhavcopy", patched: true, patched_from: "Yahoo quote" } });
  await load("AAA");
  await until("!!document.querySelector('#mine .mine-card')");
  const t = await shown("#mine .mine-top");
  expect(!t.includes("✓"), "claims an exchange match: " + t);
});

await test("M12 no buy label on 2 past trades", async () => {
  S.radar = radarAnswer([pick("AAA", { score: 91.5, trade: { n: 2, stop_pct: 0, target_pct: 50, avg_r: 0.6 },
    money: Object.assign({}, pick("x").money, { expected: 99 }) })]);
  await load();
  await rowCount(1);
  const t = await shown('#rows .row[data-sym="AAA"] .call');
  expect(!/KHARID/.test(t), "buy label on 2 past trades: " + t);
});

await test("L12 the label agrees with the score shown next to it", async () => {
  S.radar = radarAnswer([pick("AAA", { score: 74.6, money: Object.assign({}, pick("x").money, { expected: 50 }) })]);
  await load();
  await rowCount(1);
  const t = await shown('#rows .row[data-sym="AAA"] .call');
  expect(t.startsWith("KHARID ZONE"), "label and number disagree: " + t);
});

await test("M14 the header warns when live prices stop coming", async () => {
  S.quotesFail = true;
  await load();
  await until("phase === 'open'");
  await js("pollQuotes(true)");
  await js("pollQuotes(true)");
  const t = await shown("#mkt-text");
  expect(/RUKA/i.test(t), "the header still says: " + t);
});

await test("L5 a javascript: link from a feed is not clickable", async () => {
  S.news = { symbol: "AAA", events: [], filings: [], headlines: [{ time: "23 Oct 12:00", title: "Bad link",
    source: "x", link: "javascript:alert(1)", tags: [] }] };
  await load("AAA");
  await openSection("news", "la rahe");
  const n = await js("document.querySelectorAll('#mine details[data-lazy=news] a[href^=\"javascript\"]').length");
  expect(n === 0, "a javascript: link is clickable");
});

await test("L11 a dismissed alert stays dismissed after a reload", async () => {
  S.radar = Object.assign(radarAnswer([pick("AAA")]), { alerts: [{ t: "10:00", d: "2026-10-23", level: "high",
    text: "STOP: AAA 97 par aaya", symbol: "AAA", id: "a1" }] });
  await load();
  await until("!!document.querySelector('#alerts [data-dismiss]')");
  await js("document.querySelector('#alerts [data-dismiss]').click(); 1");
  await send("Page.reload");
  await until("document.readyState === 'complete' && typeof openShare === 'function'");
  await rowCount(1);
  const n = await js("document.querySelectorAll('#alerts .al').length");
  expect(n === 0, "the dismissed alert came back");
});

await test("L13 searching L&T opens Larsen & Toubro", async () => {
  S.symbols = [{ s: "LTF", n: "L&T Finance Ltd", ex: "NSE", bse: "" }, { s: "LT", n: "Larsen & Toubro Ltd", ex: "NSE", bse: "" },
    { s: "LTTS", n: "L&T Technology Services Ltd", ex: "NSE", bse: "" }];
  await load();
  await searchFor("L&T");
  await until("!!document.querySelector('#mine .mine-top .sym')");
  const sym = await shown("#mine .mine-top .sym");
  expect(sym === "LT", "opened " + sym);
});

await test("L14 a broken link hash does not break the page", async () => {
  const before = pageErrors.length;
  await load("%E0%A4");
  await sleep(600);
  expect(pageErrors.length === before, pageErrors.slice(before).join(" | "));
});

await test("L17 'Pick ke baad' says it is before charges", async () => {
  S.radar = radarAnswer([pick("AAA", { since: { entry: 100, t: "10:00" } })]);
  S.quotes = { AAA: { price: 105, chg_pct: 1, time: "13:00:00" } };
  await load();
  await until("!!(document.querySelector('[data-since=\"AAA\"]') || {}).textContent");
  const t = await js("document.querySelector('[data-since=\"AAA\"]').textContent");
  expect(/charges se pehle/i.test(t), "no charges note: " + t);
});

await test("L17 news shows its time and reloads when old", async () => {
  await load("AAA");
  const t = await openSection("news", "la rahe");
  expect(/tak ki jaankari/i.test(t), "no as-of time: " + t);
  const before = S.newsCount;
  await js(`(() => { const d = document.querySelector("#mine details[data-lazy=news]");
    d.dataset.done = String(Date.now() - 600000); d.open = false; return 1 })()`);
  await sleep(150);
  await js(`(() => { document.querySelector("#mine details[data-lazy=news]").open = true; return 1 })()`);
  await sleep(700);
  expect(S.newsCount > before, "old news was not reloaded");
});

await test("no uncaught errors in the page", async () => {
  expect(!pageErrors.length, pageErrors.join(" | "));
});

// ---------------------------------------------------------------- done
const failed = results.filter((ok) => !ok).length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
try {
  const v = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json();
  const b = new WebSocket(v.webSocketDebuggerUrl);
  await new Promise((r) => (b.onopen = r));
  b.send(JSON.stringify({ id: 1, method: "Browser.close" }));
  await sleep(300);
} catch (e) { /* fall back to kill */ }
chrome.kill();
server.close();
try { rmSync(profile, { recursive: true, force: true }); } catch (e) { /* Chrome may still hold a file */ }
process.exit(failed ? 1 : 0);
