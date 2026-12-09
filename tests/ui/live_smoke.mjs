// Smoke test of the RUNNING app (python -m nse web) in headless Chrome: the page loads under its
// Content-Security-Policy with no errors, the Top 5 fills in, and a share card with its news and
// intraday sections opens. Uses live market data through the app, so it needs the internet.
// Run from C:\Market, with the app running:  node tests/ui/live_smoke.mjs [http://127.0.0.1:8005] [TCS]
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const BASE = process.argv[2] || "http://127.0.0.1:8005";
const SYMBOL = process.argv[3] || "TCS";
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find((p) => p && existsSync(p));
if (!CHROME) { console.log("SKIPPED: Chrome or Edge not found"); process.exit(0); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const PORT = 9900 + Math.floor(Math.random() * 90);
const profile = mkdtempSync(join(tmpdir(), "munimji-live-"));
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--disable-extensions", "about:blank"], { stdio: "ignore" });
let tab;
for (let i = 0; i < 100 && !tab; i++) {
  try { tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json(); }
  catch (e) { await sleep(100); }
}
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((r) => (ws.onopen = r));
let seq = 0;
const pending = new Map(), problems = [];
ws.onmessage = (m) => {
  const j = JSON.parse(m.data);
  if (j.id && pending.has(j.id)) { pending.get(j.id)(j); pending.delete(j.id); return; }
  if (j.method === "Runtime.exceptionThrown") problems.push("exception: " + (j.params.exceptionDetails.exception?.description || j.params.exceptionDetails.text));
  // CSP violations and failed loads arrive here; Google's fonts are optional, so a font failure is not a problem
  if (j.method === "Log.entryAdded" && j.params.entry.level === "error" && !/fonts\.(googleapis|gstatic)/.test(j.params.entry.url || j.params.entry.text))
    problems.push(j.params.entry.source + ": " + j.params.entry.text);
};
const send = (method, params = {}) => new Promise((r) => { const id = ++seq; pending.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
const js = async (e) => { const r = await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true }); return r.result?.result?.value; };
async function until(e, ms) { const t = Date.now(); while (Date.now() - t < ms) { if (await js(e)) return true; await sleep(250); } return false; }

const results = [];
function check(name, ok, detail) { results.push(ok); console.log((ok ? "ok    " : "FAIL  ") + name + (ok || !detail ? "" : "\n      " + detail)); }

await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: `${BASE}/#${SYMBOL}` });
check("page and app.js load", await until("typeof openShare === 'function'", 15000));
check("Top 5 fills in", await until("document.querySelectorAll('#rows .row').length > 0", 120000),
  await js("document.querySelector('#rows').innerText.slice(0, 200)"));
check(`share card for ${SYMBOL} opens`, await until("!!document.querySelector('#mine .mine-card')", 90000),
  await js("document.querySelector('#mine').innerText.slice(0, 200)"));
for (const [kind, busy] of [["news", "la rahe"], ["intra", "padh rahe"]]) {
  await js(`(() => { const d = document.querySelector("#mine details[data-lazy=${kind}]"); if (d) d.open = true; return 1 })()`);
  const done = await until(`(() => { const b = document.querySelector("#mine details[data-lazy=${kind}] .body"); return b && !b.innerText.includes("${busy}") })()`, 90000);
  const text = await js(`(document.querySelector("#mine details[data-lazy=${kind}] .body") || {}).innerText || ""`);
  check(`${kind} section loads`, done && /tak ki jaankari/.test(text), text.slice(0, 200));
}
check("no console errors, CSP blocks or page exceptions", problems.length === 0, problems.join(" | "));

const failed = results.filter((x) => !x).length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
try {
  const v = await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json();
  const b = new WebSocket(v.webSocketDebuggerUrl);
  await new Promise((r) => (b.onopen = r));
  b.send(JSON.stringify({ id: 1, method: "Browser.close" }));
  await sleep(300);
} catch (e) { /* fall back to kill */ }
chrome.kill();
try { rmSync(profile, { recursive: true, force: true }); } catch (e) { /* still in use */ }
process.exit(failed ? 1 : 0);
