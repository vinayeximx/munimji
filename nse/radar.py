"""Radar: a live, ranked list of the best long candidates right now, plus urgent alerts.

Every couple of minutes during market hours it re-scores the universe from four kinds
of evidence and explains each point it gives or takes:

  1. The stock's own past: when its chart looked like today's, how often did a
     1-ATR-stop / 2-ATR-target trade work within 5 sessions, and what did each of the
     next 5 days return (the "day-wise" estimate). Plus the classic daily setups.
  2. Trend: the same checks as the research page.
  3. Today: the move so far, an opening-range breakout on real volume, VWAP.
  4. Catalysts: NSE filings (orders won, acquisitions, buybacks, regulatory orders,
     exchange queries), results due or just out, and negative headlines.

It ranks; it does not predict. Each pick carries its stop, target and past odds.
"""

import collections
import datetime
import re
import threading
import time
import traceback

from . import charges, core, data, ind, live, research, scan, setups
from .core import NSEError

HOLD = 5

# headlines that usually mean trouble (kept strict: "RBI policy" or "SEBI approves" are not trouble)
BAD_NEWS = re.compile(r"\b(probe|raids?|penalty|penalised|fraud|scam|show[- ]cause|arrest\w*|insolvency|"
                      r"downgrade[sd]?|default\w*|sebi (order|bars|notice|penal\w*)|i-?t (raid|search)|"
                      r"ed (raid|summons|search)|resigns?|plant (shut|fire)|fire at)\b", re.I)

# NSE filing subject -> (points, Hinglish reason). Matched by lowercase substring.
FILING_RULES = [
    ("bagging", 12, "naya order / contract mila"),
    ("receiving of orders", 12, "naya order / contract mila"),
    ("acquisition", 4, "acquisition ki khabar"),
    ("buy back", 6, "buyback"), ("buyback", 6, "buyback"),
    ("bonus", 5, "bonus share"),
    ("dividend", 2, "dividend"),
    ("action(s) taken", -6, "sarkari / regulatory order"),
    ("action(s) initiated", -6, "regulatory karyawahi"),
    ("resignation of director/kmp", -4, "bade adhikari ka istifa"),
    ("default", -25, "default ki khabar"),
    ("insolvency", -25, "insolvency"),
    ("fraud", -25, "fraud ki khabar"),
    ("pledge", -6, "promoter ne share girvi rakhe"),
    ("spurt in volume", -2, "exchange ne achanak volume par sawal kiya"),
    ("price movement", -2, "exchange ne achanak bhav par sawal kiya"),
]


def _filing_points(subject):
    s = subject.lower()
    for key, pts, why in FILING_RULES:
        if key in s:
            return pts, why
    return 0, None


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- per-stock daily profile


def profile(sym, bars, nifty_map, cfg, now, filters=True):
    """Everything that only changes once a day. None if the stock is unsuitable
    (filters=False skips the price / liquidity limits, for a share the user searched)."""
    phase, _ = core.market_phase(now)
    if bars and bars[-1].t.date() == now.date() and phase in ("open", "pre-open"):
        bars = bars[:-1]
    if len(bars) < 260:
        return None
    closes = [b.c for b in bars]
    price = closes[-1]
    turnover = ind.mean([b.c * b.v for b in bars[-20:]]) / 1e7
    if filters and (price < cfg["min_price"] or turnover < cfg["min_turnover_cr"]):
        return None
    e20, e50, e200 = ind.ema(closes, 20), ind.ema(closes, 50), ind.ema(closes, 200)
    r14, a14 = ind.rsi(closes, 14), ind.atr(bars, 14)
    _, _, mh = ind.macd(closes)
    if None in (e20[-1], e50[-1], e200[-1], r14[-1], a14[-1], mh[-1]):
        return None

    trend, why = 0, []
    for cond, good, bad in (
            (price > e200[-1], "200-din avg ke upar", "200-din avg ke neeche"),
            (e50[-1] > e200[-1], "trend mazboot (50 > 200 avg)", "trend kamzor (50 < 200 avg)"),
            (price > e20[-1], "haal me taqat (20-din avg ke upar)", "haal me kamzori"),
            (mh[-1] > 0, "raftaar badh rahi (MACD)", "raftaar ghat rahi (MACD)")):
        trend += 1 if cond else -1
        why.append((1 if cond else -1, good if cond else bad))
    if 50 <= r14[-1] < 70:
        trend += 1
    elif r14[-1] < 50 and r14[-1] > 30:
        trend -= 1
    rs3 = None
    if nifty_map and len(bars) > 63:
        d0, d1 = bars[-64].t.date(), bars[-1].t.date()
        if d0 in nifty_map and d1 in nifty_map:
            rs3 = (closes[-1] / closes[-64] - 1) * 100 - (nifty_map[d1] / nifty_map[d0] - 1) * 100
            trend += 1 if rs3 > 0 else -1
            why.append((1 if rs3 > 0 else -1, "3 mahine me Nifty se %+.1f%%" % rs3))

    # classic setups that fired on the last close, with this stock's own record
    ic = scan._indicators(bars)
    sigs = [s for s in scan._daily_signals(bars, len(bars) - 1, *ic) if s[1] == "long"]
    setups_out = []
    for name, side in sigs:
        ev = scan._evidence(bars[:-1], name, side, tuple(x[:-1] for x in ic))
        if ev:
            setups_out.append({"name": name, "n": len(ev), "win": 100.0 * sum(1 for r in ev if r >= 1.99) / len(ev),
                               "exp_r": ind.mean(ev)})

    # days that looked like today: day-wise returns and the 1-ATR / 2-ATR trade
    state = research._state(len(closes) - 1, closes, e20, e50, e200, r14, mh)
    same, allx = [], []
    for i in range(len(closes) - 1):
        s = research._state(i, closes, e20, e50, e200, r14, mh)
        if s is None:
            continue
        allx.append(i)
        if s == state:
            same.append(i)
    # each past case once: windows HOLD sessions apart, so overlapping days are not counted twice
    same_s = research._spaced([i for i in same if i + HOLD < len(closes)], HOLD)
    all_s = research._spaced([i for i in allx if i + HOLD < len(closes)], HOLD)
    use_same = len(same_s) >= 15
    idx, win = (same, same_s) if use_same else (allx, all_s)
    basis = "same" if use_same else "all"
    days = {}
    for d in range(1, HOLD + 1):
        rets = [(closes[i + d] / closes[i] - 1) * 100 for i in win]
        if rets:
            days[d] = {"n": len(rets), "up": 100.0 * sum(1 for r in rets if r > 0) / len(rets),
                       "p25": ind.percentile(rets, 25), "med": ind.percentile(rets, 50),
                       "p75": ind.percentile(rets, 75)}
    trade = research._trade_stats(research._atr_trades(bars, a14, idx, HOLD))
    above = sorted(lv for lv, _ in ind.swing_levels(bars[-180:]) if lv > price)
    return {"symbol": sym, "close": price, "res": above[0] if above else None, "prev_close": closes[-2], "atr": a14[-1], "atr_pct": a14[-1] / price * 100,
            "turnover_cr": turnover, "rsi": r14[-1], "trend": trend, "trend_why": why, "rs3": rs3,
            "setups": setups_out, "days": days, "trade": trade, "basis": basis, "n_same": len(same_s),
            "last_day": bars[-1].t.date().isoformat(), "vol_avg": ind.mean([b.v for b in bars[-20:]])}


# ---------------------------------------------------------------- scoring


SETUP_TEXT = {"breakout": "20 din ka high bhaari volume par toda", "pullback": "uptrend me 20-din avg tak wapas aaya",
              "oversold": "uptrend me 2-3 din ki tez girawat (wapsi ka mauka)",
              "nr7-inside": "7 din ki sabse chhoti range (bada move aa sakta hai)"}


def score(p, q, filings, results_soon, results_recent, intr, negnews, regime_down, live_day=True):
    """Points with reasons. Returns (score 0-100, [(pts, text)])."""
    pts = []
    day = "Aaj" if live_day else "Pichhle session"
    price = q["price"] if q else p["close"]
    if q and q.get("chg_pct") is not None:
        chg = q["chg_pct"]
    elif live_day:
        chg = None          # no live quote: the last session's move must not be shown as today's
    else:
        chg = (p["close"] / p["prev_close"] - 1) * 100

    t = p["trade"]
    if t and t["n"] >= 15:
        v = _clamp(t["avg_r"] * 40, -15, 15)
        pts.append((v, "Jab chart aisa tha (%d mauke): 5 din me target pehle %.0f%%, stop pehle %.0f%%" % (
            t["n"], t["target_pct"], t["stop_pct"])))
    d5 = p["days"].get(HOLD)
    if d5 and d5["n"] >= 15:
        pts.append((_clamp((d5["up"] - 50) * 0.3, -8, 8), "%d din baad %.0f%% baar upar tha" % (HOLD, d5["up"])))
    best = max(p["setups"], key=lambda s: s["exp_r"], default=None)
    if best and best["n"] >= 10:
        pts.append((_clamp(best["exp_r"] * 30, -15, 20), "Setup: %s (5 saal me %d baar, ausat %+.2fR)" % (
            SETUP_TEXT.get(best["name"], best["name"]), best["n"], best["exp_r"])))
    good = [w for s, w in p["trend_why"] if s > 0]
    bad = [w for s, w in p["trend_why"] if s < 0]
    if p["trend"] >= 2:
        ttxt = "Trend upar: " + ", ".join(good[:3])
    elif p["trend"] <= -2:
        ttxt = "Trend neeche: " + ", ".join(bad[:3])
    else:
        ttxt = "Trend saaf nahi"
    pts.append((p["trend"] * 2.5, ttxt))
    if p.get("res") and price < p["res"] and (p["res"] - price) < p["atr"]:
        pts.append((-6, "Rs %.2f par rukawat sirf %.1f%% upar: uske upar band ho tab behtar" % (
            p["res"], (p["res"] / price - 1) * 100)))
    # today's move, measured in the stock's own normal daily range
    a = p["atr_pct"]
    if chg is None:
        pts.append((0, "Live bhav nahi mila: aaj ki chaal pata nahi, rupaye pichhle band bhav par"))
    elif chg > 1.5 * a:
        pts.append((-6, "%s %+.1f%%: normal chaal (%.1f%%) se bahut zyada, peechha mat karo" % (day, chg, a)))
    elif chg > 0.2:
        pts.append((5, "%s %+.1f%% upar" % (day, chg)))
    elif chg < -a:
        pts.append((-8, "%s %+.1f%%: tez girawat" % (day, chg)))
    if intr:
        if intr.get("triggered") and (intr.get("rvol") or 0) >= 1.5:
            pts.append((12, "Aaj 9:15-9:30 range %s par todi, volume %.1fx" % (intr["trigger"], intr["rvol"])))
        elif intr.get("triggered"):
            pts.append((5, "Aaj opening range todi (%s)" % intr["trigger"]))
        if intr.get("below_vwap"):
            pts.append((-4, "Bhav VWAP ke neeche (din ki ausat kharid se neeche)"))
    for f in filings:
        v, why = _filing_points(f["subject"])
        if not why:
            continue
        if v > 0 and chg is not None and chg < -1:
            pts.append((0, "Khabar: %s (%s) par bhav gira, isliye point nahi" % (why, f["time"].strftime("%d %b"))))
        else:
            pts.append((v, "NSE filing: %s (%s)" % (why, f["time"].strftime("%d %b %H:%M"))))
    if results_soon:
        pts.append((-30, "Results %s ko: pehle se daav jua hai" % results_soon))
    elif results_recent and chg is not None:
        if chg >= 2:
            pts.append((8, "Results ke baad kharidari (%+.1f%%)" % chg))
        elif chg <= -2:
            pts.append((-10, "Results ke baad bikwali (%+.1f%%)" % chg))
    for h in negnews[:1]:
        pts.append((-25, "Buri khabar: %s" % h[:90]))
    if regime_down:
        pts.append((-8, "Nifty ka trend neeche: har long trade par saavdhani"))
    total = _clamp(50 + sum(v for v, _ in pts), 0, 100)
    return total, pts


# ---------------------------------------------------------------- money for an amount


def money(pick, amount, rates, slip_pct=0.0):
    """Rupees for `amount` in this pick: quantity, stop and target (1 and 2 ATR, on valid ticks),
    loss and profit after charges with slippage on the buy and on the stop (a stop order fills a
    little worse), the average past result, the worst past case, and day-wise estimates."""
    price, atr = pick["price"], pick["atr"]
    qty = int(amount // price) if price else 0
    if qty < 1:
        return None
    # valid tick prices the user can type into the broker
    bse = pick.get("bse", False)
    stop, tgt = core.to_tick(price - atr, "down", bse), core.to_tick(price + 2 * atr, "down", bse)
    slip = slip_pct / 100
    buy = price * (1 + slip)
    _, ch_s, n_s = charges.trade_pnl("long", qty, buy, stop * (1 - slip), "CNC", rates)
    _, ch_t, n_t = charges.trade_pnl("long", qty, buy, tgt, "CNC", rates)
    out = {"qty": qty, "invested": qty * price, "stop": stop, "target": tgt, "loss": n_s, "profit": n_t}
    t = pick.get("trade")
    if t:
        out["expected"] = t["avg_r"] * atr * qty - (ch_s + ch_t) / 2
        if t.get("worst_r") is not None and t["worst_r"] < -1:
            # a gap through the stop: what the worst past case would have cost at this size
            out["worst"] = t["worst_r"] * atr * qty - ch_s
    dw = []
    for d in range(1, HOLD + 1):
        x = pick["days"].get(str(d)) or pick["days"].get(d)
        if not x:
            continue

        def rs(ret):
            return charges.trade_pnl("long", qty, price, price * (1 + ret / 100), "CNC", rates)[2]
        dw.append({"day": d, "med": rs(x["med"]), "p25": rs(x["p25"]), "p75": rs(x["p75"]), "up": x["up"]})
    out["daywise"] = dw
    return out


# ---------------------------------------------------------------- the engine


class Radar:
    def __init__(self, index="nifty500"):
        self.index = index
        self.lock = threading.Lock()
        self.snap = None
        self.alerts = collections.deque(maxlen=80)
        self.profiles, self.profile_day = {}, None
        self.busy, self.error, self.next_at = False, None, 0
        self._kick = threading.Event()
        self.prev_top, self.prev_filings = {}, set()

    # -- public
    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def refresh(self):
        self._kick.set()

    def view(self, amount, cfg):
        today = core.today_ist().isoformat()
        with self.lock:
            # yesterday's STOP / TARGET alerts are history, not news
            snap, alerts = self.snap, [a for a in self.alerts if a.get("d") == today]
        out = {"busy": self.busy, "error": self.error, "alerts": alerts,
               "next_in": max(0, int(self.next_at - time.time())), "index": self.index}
        if not snap:
            out["picks"] = []
            return out
        picks = []
        tracked = getattr(self, "tracked", {})
        for p in snap["ranked"]:
            m = money(p, amount, cfg["charges"], cfg.get("slippage_pct", 0))
            if m:
                tr = tracked.get(p["symbol"])
                picks.append(dict(p, money=m, since={"entry": tr["entry"], "t": tr.get("t")} if tr else None))
            if len(picks) == 5:
                break
        out.update({k: v for k, v in snap.items() if k != "ranked"})
        out["picks"] = picks
        out["skipped_price"] = sum(1 for p in snap["ranked"][:10] if p["price"] > amount)
        return out

    def score_for(self, sym, prof, price, chg_pct):
        """Score any share (e.g. one the user searched) exactly like the Top 5, using the
        filings, results dates and market trend from the radar's latest run."""
        ranked = (self.snap or {}).get("ranked") or []
        hit = next((x for x in ranked if x["symbol"] == sym), None)
        if hit:
            return hit["score"], hit["why"]
        c = getattr(self, "ctx", None) or {}
        return score(prof, {"price": price, "chg_pct": chg_pct}, c.get("by_sym", {}).get(sym, []),
                     c.get("soon", {}).get(sym), c.get("recent", {}).get(sym), None, [],
                     c.get("regime_down", False), c.get("phase") == "open")

    # -- internals
    def _alert(self, level, text, sym=None):
        now = core.now_ist()
        with self.lock:
            self.alerts.appendleft({"t": now.strftime("%H:%M"), "d": now.date().isoformat(), "level": level,
                                    "text": text, "symbol": sym,
                                    "id": "%d-%d" % (time.time() * 1000, len(self.alerts))})

    def _loop(self):
        while True:
            try:
                self.busy = True
                self.run_once()
                self.error = None
            except Exception as e:
                traceback.print_exc()
                self.error = "%s: %s" % (type(e).__name__, e)
            finally:
                self.busy = False
            phase, _ = core.market_phase()
            wait = 120 if phase in ("open", "pre-open") else 900
            self.next_at = time.time() + wait
            self._kick.wait(wait)
            self._kick.clear()

    def _profiles(self, syms, cfg, now):
        if self.profile_day == now.date() and self.profiles:
            return self.profiles
        try:
            nb = data.daily("NIFTY", "5y", ttl=6 * 3600)[1]
        except NSEError:
            nb = []
        nmap = {b.t.date(): b.c for b in nb}
        got, _ = data.many(lambda s: data.daily(s, "5y", ttl=6 * 3600)[1], syms)
        prof = {}
        for s, bars in got.items():
            try:
                p = profile(s, bars, nmap, cfg, now)
            except Exception:
                p = None
            if p:
                prof[s] = p
        c = [b.c for b in nb]
        self.regime = None
        if len(c) > 60:
            e20, e50 = ind.ema(c, 20), ind.ema(c, 50)
            self.regime = {"close": c[-1], "down": c[-1] < e20[-1] < e50[-1], "up": c[-1] > e20[-1] > e50[-1]}
        self.profiles, self.profile_day = prof, now.date()
        return prof

    def run_once(self):
        cfg = core.load_config()
        now = core.now_ist()
        phase, note = core.market_phase(now)
        syms = [m["symbol"] for m in data.index_members(self.index)]
        bands = data.sec_bands()
        syms = [s for s in syms if bands.get(s, {}).get("series", "EQ") == "EQ"]
        prof = self._profiles(syms, cfg, now)
        quotes = data.spark_quotes(list(prof) + ["NIFTY"])
        nq = quotes.get("NIFTY")
        try:
            fil = data.announcements_all(now.date() - datetime.timedelta(days=2), now.date())
        except NSEError:
            fil = []
        by_sym = collections.defaultdict(list)
        for f in fil:
            if f["time"] >= now - datetime.timedelta(hours=48):
                by_sym[f["symbol"]].append(f)
        soon, recent = {}, {}
        # "soon" = today or the next two sessions, so Monday's results count on a Friday
        horizon = core.next_trading_day(core.next_trading_day(now.date()))
        try:
            for e in data.events(now.date() - datetime.timedelta(days=3), horizon):
                if "result" not in (e["purpose"] + e["desc"]).lower():
                    continue
                if now.date() <= e["date"] <= horizon:
                    if not (e["date"] == now.date() and any("outcome" in f["subject"].lower()
                                                              for f in by_sym.get(e["symbol"], []))):
                        soon[e["symbol"]] = e["date"].strftime("%d %b")
                elif e["date"] < now.date():
                    recent[e["symbol"]] = True
        except NSEError:
            pass
        regime = getattr(self, "regime", None) or {}
        regime_down = bool(regime.get("down"))

        def build(sym, intr=None, neg=()):
            p = prof[sym]
            q = quotes.get(sym)
            sc, why = score(p, q, by_sym.get(sym, []), soon.get(sym), recent.get(sym), intr, list(neg), regime_down,
                            phase == "open")
            return dict(symbol=sym, score=sc, why=why, price=q["price"] if q else p["close"],
                        chg_pct=q["chg_pct"] if q else None, atr=p["atr"], atr_pct=p["atr_pct"], trade=p["trade"],
                        days={str(k): v for k, v in p["days"].items()}, basis=p["basis"],
                        setups=p["setups"], rsi=p["rsi"], turnover_cr=p["turnover_cr"], results=soon.get(sym),
                        stale=phase == "open" and not q)
        ranked = sorted((build(s) for s in prof), key=lambda x: -x["score"])

        # deeper live look at the shortlist: opening-range breakout, rvol, VWAP
        short = [x["symbol"] for x in ranked[:20]]
        intr = {}
        if phase == "open":
            last_entry = core.parse_hhmm(cfg["entry_window"][1])

            def look(s):
                ss = live.load(s, now)
                if ss.day != now.date() or len(ss.bars) < 4:
                    return None
                lv = setups.opening_range(ss.bars, ss.day_open)
                trig = setups.find_trigger(ss.bars, lv, "long", last_entry, True, ss.history, 1.0)
                vw = ind.vwap(ss.bars)[-1]
                o = {"below_vwap": ss.bars[-1].c < vw}
                if trig:
                    o.update(triggered=True, trigger=trig[1].t.strftime("%H:%M"),
                             rvol=setups.rel_volume(trig[1], ss.history))
                return o
            intr, _ = data.many(look, short)

        # negative headlines for the final candidates
        def neg(s):
            try:
                items = data.google_news(data.news_query(s), 48)
            except Exception:
                return []
            return [it["title"] for it in items if BAD_NEWS.search(it["title"])]
        negs, _ = data.many(neg, short[:12])
        final = sorted((build(s, intr.get(s), negs.get(s, [])) for s in short), key=lambda x: -x["score"])
        ranked = final + [x for x in ranked if x["symbol"] not in set(short)]
        names = {m["symbol"]: m["company"] for m in data.index_members(self.index)}
        for x in ranked[:40]:
            x["name"] = names.get(x["symbol"], x["symbol"])
            # only filings that move prices: the rules above, or results / press releases
            x["filings"] = [{"t": f["time"].strftime("%d %b %H:%M"), "s": f["subject"], "link": f["link"]}
                            for f in by_sym.get(x["symbol"], [])
                            if _filing_points(f["subject"])[1] or "outcome" in f["subject"].lower()
                            or "press release" in f["subject"].lower()][:3]

        self.ctx = {"by_sym": by_sym, "soon": soon, "recent": recent, "regime_down": regime_down, "phase": phase}
        self._make_alerts(ranked, quotes, nq, by_sym, prof, phase)
        snap = {"updated": now.strftime("%d %b %H:%M:%S"), "phase": phase, "note": note,
                "universe": len(prof), "regime": regime, "nifty": nq, "ranked": ranked[:40],
                "filings_seen": len(fil)}
        with self.lock:
            self.snap = snap

    def _make_alerts(self, ranked, quotes, nq, by_sym, prof, phase):
        top = {x["symbol"]: x for x in ranked[:5]}
        first = not self.prev_top
        today = core.today_ist()
        if getattr(self, "track_day", None) != today:
            self.tracked, self.track_day = {}, today
        if not first:
            for s, x in top.items():
                if s not in self.prev_top:
                    self._alert("info", "Naya Top 5: %s (score %.0f) - %s" % (s, x["score"], max(
                        x["why"], key=lambda w: w[0])[1]), s)
            for s in self.prev_top:
                if s not in top:
                    self._alert("info", "%s Top 5 se bahar" % s, s)
        # every pick is followed for the rest of the day from the price it was picked at
        for s, x in top.items():
            self.tracked.setdefault(s, {"entry": x["price"], "atr": x["atr"], "done": False,
                                        "t": core.now_ist().strftime("%H:%M")})
        for s, tr in self.tracked.items():
            q = quotes.get(s)
            if tr["done"] or not q or phase != "open":
                continue
            if q["price"] <= tr["entry"] - tr["atr"]:
                tr["done"] = True
                self._alert("high", "STOP: %s %.2f par aaya (pick %.2f par hua tha, stop %.2f). Plan ke hisaab se "
                                    "nikal jao." % (s, q["price"], tr["entry"], tr["entry"] - tr["atr"]), s)
            elif q["price"] >= tr["entry"] + 2 * tr["atr"]:
                tr["done"] = True
                self._alert("high", "TARGET: %s %.2f par pahuncha (pick %.2f par). Munafa book karo." % (
                    s, q["price"], tr["entry"]), s)
        for s, fs in by_sym.items():
            if s not in prof:
                continue
            for f in fs:
                key = (s, f["time"].isoformat(), f["subject"])
                if key in self.prev_filings:
                    continue
                self.prev_filings.add(key)
                v, why = _filing_points(f["subject"])
                if first or not why:
                    continue
                if v >= 10:
                    self._alert("high", "ORDER: %s - %s (NSE %s)" % (s, why, f["time"].strftime("%H:%M")), s)
                elif v <= -6:
                    self._alert("high", "KHATRA: %s - %s (NSE %s)" % (s, why, f["time"].strftime("%H:%M")), s)
        if nq and nq.get("chg_pct") is not None and phase == "open" and nq["chg_pct"] <= -1:
            if not any(a["text"].startswith("MARKET GIRA") and a["t"][:2] == core.now_ist().strftime("%H")
                       for a in list(self.alerts)[:10]):
                self._alert("high", "MARKET GIRA: Nifty %+.1f%%. Naye long trade abhi mat lo." % nq["chg_pct"])
        if first:
            self._alert("info", "Radar chalu: %d share par nazar. Top 5: %s" % (len(prof), ", ".join(top)))
        self.prev_top = {s: {"price": x["price"], "atr": x["atr"]} for s, x in top.items()}
