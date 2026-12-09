"use strict";

/* ================================================================ helpers */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 2) => x == null ? "–" : Number(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
// no sign when the amount rounds to zero, so −0.3 shows as ₹0, not −₹0
const inr = (x, d = 0) => x == null ? "–" : (x < 0 && fmt(-x, d) !== fmt(0, d) ? "−" : "") + "₹" + fmt(Math.abs(x), d);
const sinr = (x, d = 0) => x == null ? "–" : (x > 0 && fmt(x, d) !== fmt(0, d) ? "+" : "") + inr(x, d);
const cls = (x) => x == null ? "flat" : x > 0 ? "up" : x < 0 ? "down" : "flat";
const arrow = (x) => x == null ? "" : x > 0 ? "▲ " : x < 0 ? "▼ " : "";
const chg = (x) => x == null ? "–" : arrow(x) + Math.abs(x).toFixed(2) + "%";
const rup = (s) => String(s ?? "").replace(/-Rs /g, "−₹").replace(/Rs\s?/g, "₹");
const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const INDICES = [["NIFTY", "NIFTY 50"], ["BANKNIFTY", "BANK NIFTY"], ["SENSEX", "SENSEX"]];

function store(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
function recall(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }

async function api(path, params) {
  const u = new URL(path, location.origin);
  Object.entries(params || {}).forEach(([k, v]) => u.searchParams.set(k, v));
  let r, j;
  try { r = await fetch(u); } catch (e) { throw new Error("App ka server band hai. Munimji.bat dobara chalao."); }
  try { j = await r.json(); } catch (e) { throw new Error("Server ne theek jawab nahi diya (HTTP " + r.status + ")."); }
  // only an HTTP failure is a failure: a 200 answer can still carry a warning in .error (the radar does)
  if (!r.ok) throw new Error(j.error || "HTTP " + r.status);
  return j;
}

// only web links from a feed become clickable (a javascript: link would run code in this page)
const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? u : "");
const hhmm = () => new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });

const amount = () => { const v = Math.round(Number($("#amount").value)); return v > 0 ? v : 10000; };
$("#amount").value = recall("amount") || "10000";

/* ================================================================ state */
let phase = "closed";
let radar = null;
let mine = null;
const lastPx = {};
const expanded = new Set();
const seenAlerts = new Set();
// alerts the user closed stay closed after a reload
const dismissed = new Set((() => { try { return JSON.parse(recall("dismissed") || "[]"); } catch (e) { return []; } })());
let firstRadar = true;
let audio = null;
let notifyOn = false;

/* ================================================================ market status */
let lastStatus = null;
let quoteFails = 0;     // live quotes that failed in a row

async function pollStatus() {
  try {
    lastStatus = await api("/api/status");
    phase = lastStatus.phase;
  } catch (e) { lastStatus = null; }
  renderMkt();
}

function renderMkt() {
  const s = lastStatus, stale = phase === "open" && quoteFails >= 2;
  $("#mkt").classList.toggle("open", phase === "open" && !stale);
  $("#mkt").classList.toggle("stale", stale);
  $("#mkt-text").textContent = !s ? "SERVER BAND" : stale ? "BHAV RUKA HUA"
    : phase === "open" ? "LIVE · " + s.now.split(", ")[1] : phase === "pre-open" ? "PRE-OPEN" : "MARKET BAND";
  $("#mkt").title = stale ? "Live bhav nahi aa raha: screen ke bhav purane ho sakte hain." : s ? s.note : "";
}

/* ================================================================ P&L pieces (shared by rows and the searched share) */
function callOf(score, expected, n) {
  const s = Math.round(score);   // the label must agree with the number printed next to it
  if (s >= 75 && expected > 0 && n >= 15) return ["buy", "KHARID ZONE"];   // never on a handful of past trades
  if (s >= 60) return ["watch", "NAZAR RAKHO"];
  return ["stop", "RUKO"];
}

function plBlock(m, scale) {
  const t = m.trade;
  const lw = Math.min(50, (Math.abs(m.loss) / scale) * 50);
  const gw = Math.min(50, (Math.max(0, m.profit) / scale) * 50);
  const exp = m.expected;
  const avgLeft = exp == null ? null : 50 + Math.max(-50, Math.min(50, (exp / scale) * 50));
  return `<div class="pl">
    <div class="pl-nums">
      <span class="loss" title="Stop lage toh">${inr(m.loss)}</span>
      <span class="avg">${exp == null ? "" : `Ausat <span class="${cls(exp)}">${sinr(exp)}</span><small>${t ? t.n + " purane mauke" : ""}</small>`}</span>
      <span class="gain" title="Target lage toh">${sinr(m.profit)}</span>
    </div>
    <div class="split" role="img" aria-label="Nuksan ${inr(m.loss)}, munafa ${sinr(m.profit)}">
      <span class="s-loss" style="width:${lw}%"></span><span class="s-gain" style="width:${gw}%"></span>
      <span class="s-zero"></span>${avgLeft == null ? "" : `<span class="s-avg" style="left:${avgLeft}%"></span>`}
    </div>
    <div class="pl-odds">
      <span>${t ? `<b class="down">${t.stop_pct.toFixed(0)}%</b> baar pehle stop` : "stop par"}${m.worst != null
        ? `<br><span title="Gap me bhav stop ko laangh sakta hai">sabse bura ${inr(m.worst)}</span>` : ""}</span>
      <span class="mid">${m.qty} share · ${inr(m.invested)} · max ${m.hold || 5} din</span>
      <span>${t ? `<b class="up">${t.target_pct.toFixed(0)}%</b> baar pehle target` : "target par"}</span>
    </div>
  </div>`;
}

function daysBlock(dw) {
  if (!dw || !dw.length) return "";
  return `<div class="days"><span>Kal se roz ka andaaza</span>${dw.map((d) =>
    `<div class="d ${Math.round(d.med) > 0 ? "g" : Math.round(d.med) < 0 ? "r" : ""}" title="Din ${d.day}: aam taur par ${sinr(d.med)}; aadhe mauke ${sinr(d.p25)} se ${sinr(d.p75)}; ${d.up.toFixed(0)}% baar upar">
       <small>Din ${d.day}</small><b>${sinr(d.med)}</b></div>`).join("")}</div>`;
}

/* ================================================================ top 5 board */
let radarSeq = 0;   // only the newest radar answer may draw the board

async function pollRadar() {
  const my = ++radarSeq;
  try {
    const x = await api("/api/radar", { amount: amount() });
    if (my !== radarSeq) return;
    radar = x;
    renderBoard();
    renderAlerts();
    renderMood();
    pollQuotes(true);
  } catch (e) {
    if (my === radarSeq) $("#upd").textContent = e.message;
  }
}

function renderBoard() {
  const x = radar;
  $("#top-sub").textContent = inr(amount()) + " lagao toh: kitna kamaoge, kitna gawaoge";
  // a failed refresh keeps the last good Top 5 on screen, and says how old it is
  $("#upd").textContent = x.error
    ? "⚠ Naya hisaab fail hua" + (x.updated ? ": dikh rahi list " + x.updated.split(" ").pop() + " ki hai" : "") + " · " + x.error
    : x.updated
      ? "Update " + x.updated.split(" ").pop() + (x.busy ? " · naya hisaab chal raha" : " · agla " + (x.next_in >= 60 ? Math.round(x.next_in / 60) + " min" : x.next_in + " sec") + " me")
      : "Radar ban raha hai…";
  $("#upd").classList.toggle("upd-err", !!x.error);
  const ol = $("#rows");
  if (!x.picks || !x.picks.length) {
    ol.innerHTML = `<li class="wait">${x.error && !x.updated
      ? "Radar abhi data nahi la paya. Thodi der me apne aap phir koshish hogi."
      : x.busy || !x.updated
        ? "500 share jaanche ja rahe hain: 5 saal ka record, aaj ki chaal, NSE ki khabrein. Lagbhag 30 second."
        : "Top share " + esc(inr(amount())) + " me nahi aate. Amount badhao."}</li>`;
    return;
  }
  const scale = Math.max(...x.picks.map((p) => Math.max(Math.abs(p.money.loss), p.money.profit)), 1);
  ol.innerHTML = x.picks.map((p, i) => rowHTML(p, i, scale)).join("")
    + (x.picks[0].score < 60 ? `<li class="wait">Aaj koi share mazboot nahi. Munimji: aaj na kharidna bhi sahi faisla hai.</li>` : "");
}

function rowHTML(p, i, scale) {
  const m = Object.assign({ hold: 5 }, p.money, { trade: p.trade });
  const [k, label] = callOf(p.score, m.expected, (p.trade || {}).n || 0);
  const open = expanded.has(p.symbol);
  const why = p.why.filter((w) => w[0] !== 0).sort((a, b) => Math.abs(b[0]) - Math.abs(a[0])).slice(0, 4);
  return `<li class="row" data-sym="${esc(p.symbol)}">
    <div class="row-main" role="button" tabindex="0" aria-expanded="${open}" aria-controls="more-${i}">
      <span class="rank">${i + 1}</span>
      <span class="who"><span class="sym">${esc(p.symbol)}</span><span class="nm">${esc(p.name || "")}</span>
        <span class="call ${k}">${label} · ${p.score.toFixed(0)}</span>
        ${p.results ? `<span class="res-warn">⚠ Results ${esc(p.results)}: pehle se daav jua jaisa</span>` : ""}
        ${p.stale ? `<span class="res-warn">⚠ Live bhav nahi mila: rupaye pichhle band bhav par</span>` : ""}</span>
      <span class="ltp"><span class="px" data-px="${esc(p.symbol)}">${fmt(p.price)}</span>
        <span class="chg ${cls(p.chg_pct)}" data-chg="${esc(p.symbol)}">${chg(p.chg_pct)}</span>
        <span class="since" data-since="${esc(p.symbol)}" data-entry="${p.since ? p.since.entry : ""}" data-qty="${m.qty}" data-t="${p.since ? esc(p.since.t || "") : ""}"></span></span>
      ${plBlock(m, scale)}
    </div>
    ${daysBlock(m.daywise)}
    <div class="more" id="more-${i}" ${open ? "" : "hidden"}>
      <p class="plan">Kharid ~${fmt(p.price)} · Stop ${fmt(m.stop)} · Target ${fmt(m.target)} · ${m.qty} share = ${inr(m.invested)}</p>
      <ul>${why.map((w) => `<li class="${w[0] > 0 ? "up" : "down"}"><span style="color:var(--text)">${esc(rup(w[1]))}</span></li>`).join("")}</ul>
      ${(p.filings || []).length ? `<p class="muted">NSE: ${p.filings.map((f) => esc(f.t + " " + f.s)).join(" · ")}</p>` : ""}
      <button class="btn" type="button" data-open="${esc(p.symbol)}">Poori jaankari</button>
    </div>
  </li>`;
}

function toggleRow(e) {
  const b = e.target.closest(".row-main");
  if (!b) return;
  if (e.type === "keydown") { if (e.key !== "Enter" && e.key !== " ") return; e.preventDefault(); }
  const li = b.closest(".row"), more = $(".more", li), sym = li.dataset.sym;
  const open = more.hidden;
  more.hidden = !open;
  b.setAttribute("aria-expanded", String(open));
  if (open) expanded.add(sym); else expanded.delete(sym);
}
$("#rows").addEventListener("click", toggleRow);
$("#rows").addEventListener("keydown", toggleRow);

$("#refresh").addEventListener("click", async () => {
  $("#upd").textContent = "Naya hisaab chal raha hai…";
  try { await api("/api/radar/refresh"); } catch (e) { /* next poll shows it */ }
  setTimeout(pollRadar, 2500);
  setTimeout(pollRadar, 9000);
});

/* ================================================================ market mood */
function renderMood() {
  const el = $("#mood"), rg = radar && radar.regime, n = radar && radar.nifty;
  if (!rg) { el.hidden = true; return; }
  const nt = n ? " · Nifty " + fmt(n.price) + " (" + chg(n.chg_pct) + ")" : "";
  el.hidden = false;
  el.className = "mood " + (rg.down ? "down" : rg.up ? "up" : "");
  el.innerHTML = rg.down
    ? `<b>MARKET GIRAWAT ME</b>${esc(nt)}. Aise market me kharidne wale trade kam jeet-te hain: kam paisa lagao, ya ruko.`
    : rg.up ? `<b>MARKET TEZI ME</b>${esc(nt)}. Achha mahaul, phir bhi har trade me stop lagao.`
    : `<b>MARKET SIDEWAYS</b>${esc(nt)}. Saaf disha nahi: chhota size rakho.`;
}

/* ================================================================ emergency alerts */
function renderAlerts() {
  const all = (radar && radar.alerts) || [];
  const fresh = all.filter((a) => !seenAlerts.has(a.id));
  all.forEach((a) => seenAlerts.add(a.id));
  // only what needs action: stop / target hit, orders, regulatory trouble, market falling
  const show = all.filter((a) => a.level === "high" && !dismissed.has(a.id)).slice(0, 3);
  $("#alerts").innerHTML = show.map((a) => {
    const good = /^(TARGET|ORDER)/.test(a.text);
    return `<div class="al ${a.level === "high" ? "high" : ""} ${good ? "good" : ""}">
      <span class="dot"></span><time>${esc(a.t)}</time><span class="txt">${esc(rup(a.text))}</span>
      ${a.symbol ? `<button class="open" type="button" data-open="${esc(a.symbol)}">Dekho</button>` : ""}
      <button type="button" data-dismiss="${esc(a.id)}" aria-label="Hatao">✕</button></div>`;
  }).join("");
  const urgent = fresh.filter((a) => a.level === "high");
  if (!firstRadar && urgent.length) {
    ring();
    if (notifyOn) urgent.slice(0, 3).forEach((a) => { try { new Notification("Munimji: zaroori", { body: rup(a.text) }); } catch (e) { /* ignore */ } });
  }
  firstRadar = false;
}

$("#alerts").addEventListener("click", (e) => {
  const d = e.target.closest("[data-dismiss]");
  if (d) {
    dismissed.add(d.dataset.dismiss);
    store("dismissed", JSON.stringify(Array.from(dismissed).slice(-200)));
    renderAlerts();
  }
});

function ring() {
  if (!audio) return;
  [0, 0.22, 0.44].forEach((t) => {
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = 880; g.gain.value = 0.12;
    o.connect(g); g.connect(audio.destination);
    o.start(audio.currentTime + t); o.stop(audio.currentTime + t + 0.14);
  });
}

$("#bell").addEventListener("click", async () => {
  const on = $("#bell").getAttribute("aria-pressed") !== "true";
  if (on) {
    try { audio = audio || new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { audio = null; }
    if ("Notification" in window && Notification.permission !== "denied") notifyOn = (await Notification.requestPermission()) === "granted";
    ring();
  } else { audio = null; notifyOn = false; }
  $("#bell").setAttribute("aria-pressed", String(on));
  $("#bell span").textContent = on ? "Alert ON" : "Alert";
});

/* ================================================================ live prices: tape, flashes, P&L since pick */
let tapeKey = "";
let quoteTick = 0;

async function pollQuotes(force) {
  quoteTick++;
  if (!force && phase !== "open" && quoteTick % 8 !== 0) return;
  const syms = INDICES.map((x) => x[0]).concat((radar && radar.picks || []).map((p) => p.symbol));
  if (mine && !mine.symbol.endsWith(".BO")) syms.push(mine.symbol);
  const uniq = Array.from(new Set(syms));
  try {
    const q = await api("/api/quotes", { s: uniq.join(",") });
    if (quoteFails) { quoteFails = 0; renderMkt(); }
    renderTape(uniq, q);
    applyLive(q);
  } catch (e) {
    // keep the last prices, but after two misses in market hours say they are stale
    quoteFails++;
    renderMkt();
  }
}

function renderTape(syms, q) {
  const key = syms.join(",");
  const name = (s) => (INDICES.find((x) => x[0] === s) || [s, s])[1];
  if (key !== tapeKey) {
    const items = syms.map((s) => `<span class="tk"><b>${esc(name(s))}</b><span data-tpx="${esc(s)}">–</span><span data-tchg="${esc(s)}"></span></span>`).join("");
    $("#tape").innerHTML = items + items;   // twice, so the loop is seamless
    tapeKey = key;
  }
  syms.forEach((s) => {
    const v = q[s];
    if (!v) return;
    $$(`[data-tpx="${CSS.escape(s)}"]`).forEach((el) => { el.textContent = fmt(v.price); });
    $$(`[data-tchg="${CSS.escape(s)}"]`).forEach((el) => { el.textContent = chg(v.chg_pct); el.className = cls(v.chg_pct); });
  });
}

function applyLive(q) {
  Object.entries(q).forEach(([s, v]) => {
    const prev = lastPx[s];
    lastPx[s] = v.price;
    $$(`[data-px="${CSS.escape(s)}"]`).forEach((el) => {
      el.textContent = fmt(v.price);
      if (prev != null && prev !== v.price && !reduced) {
        el.classList.remove("fl-up", "fl-down"); void el.offsetWidth;
        el.classList.add(v.price > prev ? "fl-up" : "fl-down");
      }
    });
    $$(`[data-chg="${CSS.escape(s)}"]`).forEach((el) => { el.textContent = chg(v.chg_pct); el.className = "chg " + cls(v.chg_pct); });
    $$(`[data-since="${CSS.escape(s)}"]`).forEach((el) => {
      const entry = Number(el.dataset.entry), qty = Number(el.dataset.qty);
      if (!entry || !qty || phase !== "open") { el.textContent = ""; return; }
      const pl = qty * (v.price - entry);
      el.textContent = "Pick (" + el.dataset.t + ") ke baad " + sinr(pl) + " (charges se pehle)";
      el.className = "since " + cls(pl);
      el.title = "Radar ne " + el.dataset.t + " par " + fmt(entry) + " par chuna tha. Charges se pehle.";
    });
  });
}

/* ================================================================ search */
let SYMS = [];
let shown = [];
let active = -1;
const STOP = new Set(["OF", "AND", "THE", "&", "LTD", "LTD.", "LIMITED", "CO", "CO."]);
const EX_RANK = { "NSE+BSE": 0, NSE: 1, BSE: 2 };

async function loadSymbols() {
  try {
    SYMS = (await api("/api/symbols")).map((r) => {
      const name = r.n.toUpperCase(), words = name.split(/[\s\-.,()]+/).filter(Boolean);
      return Object.assign({}, r, { S: r.s.toUpperCase(), N: name, W: words, I: words.filter((w) => !STOP.has(w)).map((w) => w[0]).join("") });
    });
    $("#q").placeholder = "Share dhundho: " + SYMS.length.toLocaleString("en-IN") + " NSE + BSE share (LIC, SBI, Reliance…)";
  } catch (e) { $("#q").placeholder = "Symbol likh ke Enter dabao (list load nahi hui)"; }
}

function search(q) {
  q = q.trim().toUpperCase();
  if (!q) return [];
  const qa = q.replace(/[^A-Z0-9]/g, "");   // "L&T" -> "LT": matches the symbol LT and the initials of Larsen & Toubro
  const b = [[], [], [], [], []];
  for (const s of SYMS) {
    if (s.S === q || s.S === q + ".BO" || s.bse === q || (qa !== q && s.S === qa)) b[0].push(s);
    else if (s.S.startsWith(q)) b[1].push(s);
    else if (qa.length >= 2 && s.I.startsWith(qa)) b[2].push(s);
    else if (s.W.some((w) => w.startsWith(q))) b[3].push(s);
    else if (q.length >= 3 && s.N.includes(q)) b[4].push(s);
  }
  const order = (x, y) => (EX_RANK[x.ex] - EX_RANK[y.ex]) || (x.S.length - y.S.length) || x.S.localeCompare(y.S);
  return b.flatMap((x) => x.sort(order)).slice(0, 30);
}

function renderOpts() {
  const ul = $("#opts");
  if (!shown.length) { ul.hidden = true; $("#q").setAttribute("aria-expanded", "false"); return; }
  ul.innerHTML = shown.map((s, i) => `<li role="option" id="opt-${i}" aria-selected="${i === active}" data-i="${i}">
    <span class="o-sym">${esc(s.s)}</span><span class="o-ex">${esc(s.ex)}</span><span class="o-name">${esc(s.n)}</span></li>`).join("");
  ul.hidden = false;
  $("#q").setAttribute("aria-expanded", "true");
  if (active >= 0) { $("#q").setAttribute("aria-activedescendant", "opt-" + active); const el = $("#opt-" + active); if (el) el.scrollIntoView({ block: "nearest" }); }
}

function choose(s) { shown = []; active = -1; renderOpts(); $("#q").value = s.s + " · " + s.n; openShare(s.s); }

$("#q").addEventListener("input", (e) => { shown = search(e.target.value); active = shown.length ? 0 : -1; renderOpts(); });
$("#q").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown" && shown.length) { active = (active + 1) % shown.length; renderOpts(); e.preventDefault(); }
  else if (e.key === "ArrowUp" && shown.length) { active = (active - 1 + shown.length) % shown.length; renderOpts(); e.preventDefault(); }
  else if (e.key === "Enter") {
    e.preventDefault();
    if (active >= 0 && shown[active]) choose(shown[active]);
    else { const raw = $("#q").value.split("·")[0].trim(); if (raw) { const m = search(raw); m.length ? choose(m[0]) : openShare(raw); } }
  } else if (e.key === "Escape") { shown = []; renderOpts(); }
});
$("#opts").addEventListener("mousedown", (e) => { const li = e.target.closest("li"); if (li) { e.preventDefault(); choose(shown[Number(li.dataset.i)]); } });
$("#q").addEventListener("blur", () => setTimeout(() => { shown = []; renderOpts(); }, 120));

/* ================================================================ the searched share */
let shareSeq = 0;   // only the newest research answer may draw the card (a slow older one is dropped)

async function openShare(sym) {
  const my = ++shareSeq;
  const box = $("#mine");
  box.hidden = false;
  box.innerHTML = `<div class="loading"><span class="spin"></span>${esc(sym)}: bhav, 5 saal ka record aur khabrein jaanch rahe hain…</div>`;
  box.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
  try {
    const r = await api("/api/research", { s: sym, amount: amount() });
    if (my !== shareSeq) return;
    mine = r;
    renderMine(mine);
    history.replaceState(null, "", "#" + encodeURIComponent(mine.symbol));
    pollQuotes(true);
  } catch (e) {
    if (my === shareSeq) box.innerHTML = `<div class="err">${esc(sym)}: ${esc(e.message)}</div>`;
  }
}

function spark(c) {
  const v = c.c.slice(-126);
  if (v.length < 2) return "";
  const lo = Math.min(...v), hi = Math.max(...v), W = 600, H = 70, span = hi - lo || 1;
  const pts = v.map((p, i) => [(i / (v.length - 1)) * W, H - 4 - ((p - lo) / span) * (H - 8)]);
  const line = pts.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
  const up = v[v.length - 1] >= v[0];
  const col = up ? "var(--gain)" : "var(--loss)";
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="6 mahine ka bhav">
      <defs><linearGradient id="sg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${col};stop-opacity:.28"/><stop offset="1" style="stop-color:${col};stop-opacity:0"/></linearGradient></defs>
      <polygon points="0,${H} ${line} ${W},${H}" fill="url(#sg)"/><polyline points="${line}" fill="none" style="stroke:${col}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <p class="spark-cap">6 mahine: ${fmt(v[0])} → ${fmt(v[v.length - 1])} <span class="${up ? "up" : "down"}">${chg((v[v.length - 1] / v[0] - 1) * 100)}</span></p>`;
}

function headlineFor(kind, why) {
  const neg = why.filter((w) => w[0] < 0).sort((a, b) => a[0] - b[0])[0];
  const pos = why.filter((w) => w[0] > 0).sort((a, b) => b[0] - a[0])[0];
  if (kind === "buy") return "Saboot achha hai. " + (pos ? pos[1] + "." : "") + " Stop ke saath hi lena.";
  if (kind === "watch") return (neg ? neg[1] : "Saboot aadha-adhoora hai") + ". Abhi nazar rakho.";
  return (neg ? neg[1] : "Saboot kamzor hai") + ". Abhi ruko.";
}

function renderMine(r) {
  const g = r.guide, p = r.price, m = r.pnl;
  let k, label, head;
  if (r.radar && m) {
    [k, label] = callOf(r.radar.score, m.expected, (m.trade || {}).n || 0);
    label += " · " + r.radar.score.toFixed(0);
    head = headlineFor(k, r.radar.why);
  } else {
    k = { green: "buy", amber: "watch", red: "stop", grey: "watch" }[g.color] || "watch";
    label = g.verdict;
    head = g.headline;
  }
  const soon = (r.events || []).filter((e) => e.days >= 0 && e.days <= 14);
  // a tick only for a real check against the exchange's own file
  const v = r.verify || {};
  const checked = v.match ? "✓ " + v.source + " se mila"
    : v.patched && v.patched_from && v.patched_from !== "Yahoo quote" ? "✓ " + v.patched_from + " se liya"
      : v.patched ? "Exchange ki file abhi nahi aayi: bhav Yahoo ka" : "";
  let h = `<article class="mine-card">
    <div class="mine-top">
      <div><span class="sym">${esc(r.symbol.replace(/\.BO$/, ""))}</span><span class="nm">${esc(r.name)} · ${esc(r.exchange)}</span>
        <span class="call ${k}">${esc(label)}</span></div>
      <div class="ltp"><span class="px" data-px="${esc(r.symbol)}">${fmt(p.last)}</span>
        <span class="chg ${cls(p.change_pct)}" data-chg="${esc(r.symbol)}">${chg(p.change_pct)}</span>
        <span class="since muted">${esc(checked)}</span></div>
    </div>
    <button class="close" type="button" id="mine-close" aria-label="Band karo">✕</button>
    <p class="mine-head">${esc(rup(head))}${soon.length ? ` <span class="tag">${esc(soon[0].purpose)}: ${esc(soon[0].date)}</span>` : ""}</p>
    ${(r.warnings || []).map((w) => `<p class="warn-line">${esc(rup(w))}</p>`).join("")}`;
  if (m) {
    h += plBlock(m, Math.max(Math.abs(m.loss), m.profit, 1)) + daysBlock(m.daywise);
  } else {
    h += `<p class="err">${esc(rup(r.estimate && r.estimate.error) || "Is share ka kam se kam 1 saal ka data nahi mila, isliye munafa / nuksan ka hisaab nahi bana.")}</p>`;
  }
  h += spark(r.chart);
  const reasons = r.trend.reasons.map((x) => `<li class="${x.s > 0 ? "up" : x.s < 0 ? "down" : ""}"><span style="color:var(--text)">${esc(x.t)}</span></li>`).join("");
  const whyList = r.radar ? r.radar.why.filter((w) => w[0] !== 0).sort((a, b) => Math.abs(b[0]) - Math.abs(a[0]))
    .map((w) => `<li class="${w[0] > 0 ? "up" : "down"}"><span style="color:var(--text)">${esc(rup(w[1]))}</span></li>`).join("") : "";
  h += `<details><summary>Munimji aisa kyun keh rahe hain</summary><div class="body">${whyList ? `<ul>${whyList}</ul>` : ""}
      <p class="muted">Aur baatein:</p><ul>${g.points.map((x) => `<li>${esc(rup(x))}</li>`).join("")}</ul>
      <p class="muted">Trend ki jaanch (score ${r.trend.score > 0 ? "+" : ""}${r.trend.score}):</p><ul>${reasons}</ul></div></details>
    <details data-lazy="news"><summary>Khabrein aur results</summary><div class="body muted">Khabrein la rahe hain…</div></details>
    ${r.exchange === "NSE" ? `<details data-lazy="intra"><summary>Aaj ka intraday</summary><div class="body muted">5-minute candles padh rahe hain…</div></details>` : ""}
    <details><summary>Company ke quarter results</summary><div class="body">${fundTable(r.fundamentals)}</div></details>
    <details><summary>Plan aur pakke usool</summary><div class="body"><ul>${g.plan.map((x) => `<li>${esc(rup(x))}</li>`).join("")}</ul>
      <p class="muted">Pakke usool:</p><ul>${g.rules.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></details>
  </article>`;
  $("#mine").innerHTML = h;
  $("#mine-close").addEventListener("click", () => {
    shareSeq++;   // an answer still on its way must not reopen the card
    $("#mine").hidden = true; mine = null; history.replaceState(null, "", location.pathname);
  });
  // load when first opened, and again when reopened after 5 minutes (news and the intraday status move)
  $$("#mine details[data-lazy]").forEach((d) => d.addEventListener("toggle", () => {
    if (!d.open || (d.dataset.done && Date.now() - Number(d.dataset.done) < 5 * 60000)) return;
    d.dataset.done = String(Date.now());
    (d.dataset.lazy === "news" ? loadNews : loadIntra)(r.symbol, $(".body", d));
  }));
}

function fundTable(rows) {
  if (!rows || !rows.length) return `<p class="muted">Is share ke quarter results free data me nahi mile.</p>`;
  return `<table><thead><tr><th>Quarter</th><th class="n">Bikri (₹ cr)</th><th class="n">Munafa (₹ cr)</th><th class="n">Munafa saal-dar-saal</th></tr></thead><tbody>${
    rows.map((q) => `<tr><td>${esc(q.q)}</td><td class="n">${fmt(q.revenue_cr, 0)}</td><td class="n">${fmt(q.profit_cr, 0)}</td>
      <td class="n ${cls(q.profit_yoy)}">${q.profit_yoy == null ? "–" : (q.profit_yoy > 0 ? "+" : "") + q.profit_yoy.toFixed(0) + "%"}</td></tr>`).join("")
  }</tbody></table>`;
}

async function loadNews(sym, el) {
  try {
    const x = await api("/api/news", { s: sym, hours: 72 });
    // events: null means the calendar could not be read, which is not the same as "nothing coming"
    let h = x.events === null ? `<p class="warn-line">${esc(x.events_error || "Results calendar nahi mila: taareekh khud check karo.")}</p>`
      : x.events.map((e) => `<p><span class="tag">${esc(e.date)}</span> <b>${esc(e.purpose)}</b>: ${esc(e.desc)}</p>`).join("")
        || `<p class="muted">Agle 30 din me results / board meeting nahi.</p>`;
    const link = (url, text) => safeUrl(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : esc(text);
    h += x.filings.slice(0, 4).map((a) => `<div class="n-item">${link(a.link, a.subject)}
      ${a.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}<small>NSE · ${esc(a.time)}</small></div>`).join("");
    h += x.headlines.slice(0, 8).map((it) => `<div class="n-item">${link(it.link, it.title)}
      ${it.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}<small>${esc(it.source)} · ${esc(it.time)}</small></div>`).join("");
    el.className = "body";
    el.innerHTML = `<p class="muted asof">${hhmm()} tak ki jaankari</p>` + (h || `<p class="muted">Koi khabar nahi.</p>`);
  } catch (e) { el.textContent = e.message; }
}

async function loadIntra(sym, el) {
  try {
    const x = await api("/api/intraday", { s: sym, amount: amount() });
    const hs = x.history, st = x.status;
    const status = { triggered: "Aaj breakout ho gaya", waiting: "Breakout ka intezaar", expired: "Aaj ka mauka khatam",
      forming: "9:15-9:30 ki range ban rahi hai", "not-open": "Market abhi khula nahi" }[st.status] || st.status;
    let h = `<p><b>${esc(status)}</b> · ${esc(st.day)}</p>`;
    // the engine's own warnings, e.g. "moved 2.4% since the trigger: re-plan or skip"
    h += (x.lines || []).filter((l) => l.startsWith("!")).map((l) => `<p class="warn-line">${esc(l.slice(1).trim())}</p>`).join("");
    if (x.today_plan) {
      const t = x.today_plan;
      h += `<p>Abhi ₹${fmt(t.entry)} par lete toh (${t.qty} share): stop ${fmt(t.stop)} par <b class="down">${inr(t.loss)}</b>, target ${fmt(t.target)} par <b class="up">${sinr(t.profit)}</b></p>`;
    } else if (x.today_note) {
      h += `<p class="warn-line">${esc(x.today_note)}</p>`;
    }
    if (hs) {
      h += `<p>Pichhle ${hs.sessions} din me ye intraday rule ${hs.fired} baar laga. ${inr(amount())} par:
        kul <b class="${cls(hs.total)}">${sinr(hs.total)}</b>, ausat <b class="${cls(hs.avg)}">${sinr(hs.avg)}</b> har trade, ${hs.win_pct.toFixed(0)}% trade me munafa.</p>
        <p class="muted">${hs.total > 0 && hs.fired >= 10 ? "Is share par intraday haal me fayde me raha." : hs.fired < 10 ? "Mauke kam, record par bharosa mat karo." : "Is share par intraday haal me ghaate me raha: isse bacho."}</p>`;
    } else h += `<p class="muted">Pichhle 60 din me ye rule nahi laga.</p>`;
    el.className = "body";
    el.innerHTML = `<p class="muted asof">${hhmm()} tak ki jaankari</p>` + h;
  } catch (e) { el.textContent = e.message; }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-open]");
  if (!b) return;
  const s = SYMS.find((x) => x.s === b.dataset.open);
  $("#q").value = s ? s.s + " · " + s.n : b.dataset.open;
  openShare(b.dataset.open);
});

/* ================================================================ looks: theme, view, text size (saved in this browser) */
const THEMES = [
  ["raat", "Raat", "Gehra neela terminal. Andhere me aankh ko aaram."],
  ["din", "Din", "Safed aur saaf. Roshni me padhna aasaan."],
  ["bahi", "Bahi-khata", "Munimji ka laal bahi: peela kaagaz, syahi ke ankde."],
  ["led", "LED board", "Dalal Street ki chamakti bhav patti."],
];
const PREFS = { theme: ["auto", ...THEMES.map((t) => t[0])], view: ["full", "compact"], size: ["normal", "big"] };
const lightQ = window.matchMedia("(prefers-color-scheme: light)");
const looks = {};
Object.entries(PREFS).forEach(([k, ok]) => { const v = recall(k); looks[k] = ok.includes(v) ? v : (k === "theme" ? "raat" : ok[0]); });

$("#looks-themes").innerHTML = THEMES.map(([id, name, desc]) => `<button class="th" type="button" data-set-theme="${id}" aria-pressed="false">
    <span class="th-prev" data-theme="${id}" aria-hidden="true">
      <span class="th-top"><b>TCS</b><span>₹2,530.00</span></span>
      <span class="th-pl"><span class="th-l">−₹305</span><span class="th-bar"><i></i><i></i></span><span class="th-g">+₹503</span></span>
    </span>
    <span class="th-name">${name}</span><small>${desc}</small></button>`).join("")
  + `<button class="th th-auto" type="button" data-set-theme="auto" aria-pressed="false">
    <span class="th-name">Auto</span><small>Computer light par ho toh Din, dark par Raat</small></button>`;

function applyLooks() {
  const d = document.documentElement;
  d.dataset.theme = looks.theme === "auto" ? (lightQ.matches ? "din" : "raat") : looks.theme;
  d.dataset.view = looks.view;
  d.dataset.size = looks.size;
  $$("[data-set-theme]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.setTheme === looks.theme)));
  $$("#looks .seg button").forEach((b) => b.setAttribute("aria-pressed", String(looks[b.parentElement.dataset.pref] === b.dataset.v)));
  $('meta[name="theme-color"]').content = getComputedStyle($(".bar")).backgroundColor;
}

function setLooksOpen(open, refocus) {
  $("#looks").hidden = !open;
  $("#looks-btn").setAttribute("aria-expanded", String(open));
  if (open) ($("#looks .th[aria-pressed='true']") || $("#looks .th")).focus();
  else if (refocus) $("#looks-btn").focus();
}

$("#looks-btn").addEventListener("click", () => setLooksOpen($("#looks").hidden));
$("#looks").addEventListener("click", (e) => {
  const t = e.target.closest("[data-set-theme]"), v = e.target.closest(".seg button");
  if (e.target.closest("[data-close-looks]")) { setLooksOpen(false, true); return; }
  if (t) { looks.theme = t.dataset.setTheme; store("theme", looks.theme); }
  else if (v) { const k = v.parentElement.dataset.pref; looks[k] = v.dataset.v; store(k, looks[k]); }
  else return;
  applyLooks();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#looks").hidden) setLooksOpen(false, true); });
document.addEventListener("click", (e) => { if (!$("#looks").hidden && !e.target.closest(".looks-wrap")) setLooksOpen(false); });
lightQ.addEventListener("change", () => { if (looks.theme === "auto") applyLooks(); });
applyLooks();

/* ================================================================ start */
$("#amount").addEventListener("change", () => {
  store("amount", String(amount()));
  pollRadar();
  if (mine) openShare(mine.symbol);
});

pollStatus();
setInterval(pollStatus, 60000);
pollRadar();
setInterval(pollRadar, 30000);
setInterval(() => pollQuotes(false), 15000);
loadSymbols().then(() => {
  let h = "";
  try { h = decodeURIComponent(location.hash.slice(1)); } catch (e) { /* a broken link: open nothing */ }
  if (h) openShare(h);
});
