"""Research engine shared by the CLI (`analyze`) and the web app: one call,
one dict with everything about a stock, including what an amount of money
would have made or lost in this stock's own past situations like today's."""

import concurrent.futures
import datetime

from . import backtest, charges, core, data, entry, ind, news as news_mod, setups
from .core import NSEError


def resolve(sym):
    """NSE symbol when the stock trades on NSE, else TICKER.BO (BSE only).
    A 6-digit BSE scrip code (500325) is looked up in the symbol list."""
    s = data.clean_symbol(sym)
    if s.isdigit() and len(s) == 6:
        hit = next((r["s"] for r in data.symbol_master() if r.get("bse") == s), None)
        if hit:
            return hit
    return s


def _ret(closes, n):
    if len(closes) <= n or not closes[-1 - n]:
        return None
    return (closes[-1] / closes[-1 - n] - 1) * 100


def _cagr(closes, years):
    n = int(round(250 * years))
    if len(closes) <= n or closes[-1 - n] <= 0:
        return None
    return ((closes[-1] / closes[-1 - n]) ** (1.0 / years) - 1) * 100


def _state(i, closes, e20, e50, e200, r14, mh):
    if None in (e20[i], e50[i], e200[i], r14[i], mh[i]):
        return None
    r = r14[i]
    rb = 0 if r < 30 else 1 if r < 50 else 2 if r < 70 else 3
    return (closes[i] > e200[i], e50[i] > e200[i], closes[i] > e20[i], rb, mh[i] > 0)


def _summ(rets):
    if not rets:
        return None
    up = sum(1 for r in rets if r > 0)
    lo, hi = ind.wilson(up, len(rets))
    return {"n": len(rets), "up_pct": 100.0 * up / len(rets), "ci": [lo * 100, hi * 100],
            "median": ind.percentile(rets, 50), "p10": ind.percentile(rets, 10), "p25": ind.percentile(rets, 25),
            "p75": ind.percentile(rets, 75), "p90": ind.percentile(rets, 90)}


def _spaced(idxs, gap):
    """Indices at least `gap` apart (the earliest first): windows that overlap share most of
    their days, so counting each of them would claim more past cases than really exist."""
    out, nxt = [], None
    for i in idxs:
        if nxt is None or i >= nxt:
            out.append(i)
            nxt = i + gap
    return out


def _atr_trades(bars, a14, idxs, hold=10, r_mult=2.0):
    """For each day in idxs, buy at the next session's open (a day's signal is only known at
    its close), stop 1 ATR, target 2 ATR, exit after `hold` sessions. One trade at a time.
    Returns list of (outcome, r)."""
    out, nxt = [], -1
    for i in idxs:
        if i < nxt or i + hold >= len(bars) or not a14[i]:
            continue
        e, risk = bars[i + 1].o, a14[i]
        stop, tgt = e - risk, e + r_mult * risk
        res, j = None, i + 1
        for j in range(i + 1, i + hold + 1):
            b = bars[j]
            if b.l <= stop:
                res = ("stop", ((b.o if b.o <= stop else stop) - e) / risk)
                break
            if b.h >= tgt:
                res = ("target", r_mult)
                break
        if res is None:
            res = ("time", (bars[j].c - e) / risk)
        out.append(res)
        nxt = j + 1
    return out


def _trade_stats(trades):
    if not trades:
        return None
    n = len(trades)
    t = sum(1 for o, _ in trades if o == "target")
    s = sum(1 for o, _ in trades if o == "stop")
    lo, hi = ind.wilson(sum(1 for _, r in trades if r > 0), n)
    return {"n": n, "target_pct": 100.0 * t / n, "stop_pct": 100.0 * s / n, "time_pct": 100.0 * (n - t - s) / n,
            "avg_r": ind.mean([r for _, r in trades]), "win_ci": [lo * 100, hi * 100],
            "win_pct": 100.0 * sum(1 for _, r in trades if r > 0) / n,
            "worst_r": min(r for _, r in trades)}


def _safe(fut, default=None):
    try:
        return fut.result()
    except Exception:
        return default


def compute(sym, amount=10000.0, cfg=None, fwd=10):
    cfg = cfg or core.load_config()
    sym = resolve(sym)
    is_bse = sym.endswith(".BO")
    now = core.now_ist()
    phase, phase_note = core.market_phase(now)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        f_daily = ex.submit(data.daily, sym, "5y")
        f_nifty = ex.submit(data.daily, "NIFTY", "5y")
        f_bands = ex.submit(data.sec_bands)
        f_fno = ex.submit(data.fno_symbols)
        f_events = ex.submit(data.events, now.date() - datetime.timedelta(days=1),
                             now.date() + datetime.timedelta(days=30))
        f_fund = ex.submit(data.fundamentals, sym)
        f_bse = ex.submit(data.latest_bse_bhav)
        f_nse = ex.submit(data.latest_bhav)
        meta, bars = f_daily.result()
        nifty = _safe(f_nifty, (None, []))[1]
        bands, fno = _safe(f_bands, {}), _safe(f_fno, set())
        events = _safe(f_events)
        fund = _safe(f_fund)
        bse_day, bse = _safe(f_bse, (None, None))
        nse_day, nse = _safe(f_nse, (None, None))

    r = {"symbol": sym, "exchange": "BSE" if is_bse else "NSE", "as_of": now.isoformat(),
         "market": {"phase": phase, "note": phase_note}, "amount": amount, "warnings": []}
    name = meta.get("longName") or meta.get("shortName") or data.company_name(sym) or sym
    r["name"] = name
    if len(bars) < 60:
        r["limited"] = True
        r["warnings"].append("Is stock ka free data me sirf %d din ka itihas hai: poora analysis sambhav "
                             "nahi." % len(bars))
    partial = bars[-1].t.date() == now.date() and phase in ("open", "pre-open")
    closes = [b.c for b in bars]
    vols = [b.v for b in bars]
    price, prevc = closes[-1], (closes[-2] if len(closes) > 1 else closes[-1])
    live_px = meta.get("regularMarketPrice")
    if partial and live_px:
        price = live_px
    r["price"] = {"last": price, "prev_close": prevc, "change_pct": (price / prevc - 1) * 100,
                  "day_high": meta.get("regularMarketDayHigh"), "day_low": meta.get("regularMarketDayLow"),
                  "live": partial, "bar_date": bars[-1].t.date().isoformat(),
                  "time": core.from_ts(meta["regularMarketTime"]).strftime("%d %b %H:%M")
                  if meta.get("regularMarketTime") else None}

    # ---- verification against the exchange's own file
    chk = bars[-2] if partial and len(bars) > 1 else bars[-1]
    off, offday, src = None, None, None
    if not is_bse and nse and sym in nse:
        off, offday, src = nse[sym], nse_day, "NSE bhavcopy"
    elif is_bse and bse and sym[:-3] in bse:
        off, offday, src = bse[sym[:-3]], bse_day, "BSE bhavcopy"
    if off and offday == chk.t.date():
        r["verify"] = {"day": offday.isoformat(), "ours": chk.c, "official": off["close"], "source": src,
                       "match": abs(off["close"] - chk.c) <= max(0.05, off["close"] * 0.0005)}
    else:
        r["verify"] = {"day": offday.isoformat() if offday else None, "source": src, "match": None}
    if meta.get("patched_day") == chk.t.date().isoformat():
        # Yahoo's daily series lagged; that session's bar was filled in from patched_from
        # (an exchange file, or Yahoo's own quote before the exchange publishes its file)
        r["verify"]["patched"] = True
        r["verify"]["patched_from"] = meta.get("patched_from")

    # ---- indicators
    e20, e50, e200 = ind.ema(closes, 20), ind.ema(closes, 50), ind.ema(closes, 200)
    r14 = ind.rsi(closes, 14)
    a14 = ind.atr(bars, 14)
    ad = ind.adx(bars, 14)
    _, _, mh = ind.macd(closes)
    _, bbu, bbl = ind.bollinger(closes)
    yr = bars[-250:]
    hi52, lo52 = max(b.h for b in yr), min(b.l for b in yr)
    avgv = ind.mean(vols[-21:-1]) if len(vols) > 21 else None
    vr = vols[-1] / avgv if avgv else None

    reasons, score = [], 0

    def sig(cond, good, bad, w=1):
        nonlocal score
        if cond is None:
            return
        score += w if cond else -w
        reasons.append({"s": 1 if cond else -1, "t": good if cond else bad})

    if e200[-1]:
        sig(price > e200[-1], "200-din average ke upar: lambi muddat ka trend upar", "200-din average ke neeche: "
            "lambi muddat ka trend neeche")
        sig(e50[-1] > e200[-1], "50-din average 200-din ke upar: trend mazboot", "50-din average 200-din ke "
            "neeche: trend kamzor")
    if e20[-1]:
        sig(price > e20[-1], "20-din average ke upar: haal ki taqat", "20-din average ke neeche: haal ki kamzori")
    rv = r14[-1]
    if rv is not None:
        if rv >= 70:
            reasons.append({"s": 0, "t": "RSI %.0f: zyada khareeda gaya (overbought), girawat aa sakti hai" % rv})
        elif rv <= 30:
            reasons.append({"s": 0, "t": "RSI %.0f: zyada becha gaya (oversold), uchhal aa sakta hai par trend "
                                         "neeche hai" % rv})
        else:
            sig(rv >= 50, "RSI %.0f: momentum positive" % rv, "RSI %.0f: momentum negative" % rv)
    if mh[-1] is not None:
        sig(mh[-1] > 0, "MACD signal ke upar: raftaar badh rahi hai", "MACD signal ke neeche: raftaar ghat rahi hai")
    rs = {}
    if nifty:
        nm = {b.t.date(): b.c for b in nifty}
        for label, n in (("1M", 21), ("3M", 63), ("6M", 126), ("1Y", 250)):
            if len(bars) > n:
                d0, d1 = bars[-1 - n].t.date(), bars[-1].t.date()
                if d0 in nm and d1 in nm:
                    rs[label] = _ret(closes, n) - (nm[d1] / nm[d0] - 1) * 100
        if "3M" in rs:
            sig(rs["3M"] > 0, "3 mahine me Nifty se %.1f%% aage" % rs["3M"], "3 mahine me Nifty se %.1f%% peeche"
                % -rs["3M"])
    if vr and vr >= 1.3 and not partial:
        sig(price > prevc, "badhe volume (%.1fx) par tezi: kharidaar haavi" % vr,
            "badhe volume (%.1fx) par girawat: bechne wale haavi" % vr)
    bias = "BULLISH" if score >= 3 else "BEARISH" if score <= -3 else "NEUTRAL"
    r["trend"] = {"score": score, "bias": bias, "reasons": reasons, "adx": ad[-1]}
    r["numbers"] = {"ema20": e20[-1], "ema50": e50[-1], "ema200": e200[-1], "rsi": rv, "atr": a14[-1],
                    "atr_pct": a14[-1] / price * 100 if a14[-1] else None, "macd_hist": mh[-1],
                    "bb_up": bbu[-1], "bb_lo": bbl[-1], "hi52": hi52, "lo52": lo52,
                    "from_high_pct": (1 - price / hi52) * 100, "from_low_pct": (price / lo52 - 1) * 100,
                    "vol_x": vr, "returns": {k: _ret(closes, n) for k, n in
                                             (("1W", 5), ("1M", 21), ("3M", 63), ("6M", 126), ("1Y", 250))},
                    "rs_nifty": rs, "cagr": {"1Y": _cagr(closes, 1), "3Y": _cagr(closes, 3), "5Y": _cagr(closes, 5)}}

    # ---- delivery % (NSE only)
    deliv = []
    if not is_bse and nse_day:
        d = nse_day
        for _ in range(5):
            bb = nse if d == nse_day else data.bhav_full(d)
            if bb and sym in bb and bb[sym]["deliv_pct"] is not None:
                deliv.append({"day": d.isoformat(), "pct": bb[sym]["deliv_pct"]})
            d = core.prev_trading_day(d)
    r["delivery"] = deliv

    # ---- levels
    pb = bars[-2] if partial and len(bars) > 1 else bars[-1]
    pv = ind.pivots(pb.h, pb.l, pb.c)
    lv = ind.swing_levels(bars[-180:])
    r["levels"] = {"pivots": pv,
                   "support": [{"p": l, "n": t} for l, t in sorted([x for x in lv if x[0] < price],
                                                                   key=lambda x: -x[0])[:3]],
                   "resistance": [{"p": l, "n": t} for l, t in sorted([x for x in lv if x[0] > price],
                                                                      key=lambda x: x[0])[:3]]}

    # ---- exchange facts and events
    facts = {"series": None, "band": None, "fno": sym in fno, "t2t": False}
    if not is_bse and sym in bands:
        facts["series"], facts["band"] = bands[sym]["series"], bands[sym]["band"]
        facts["t2t"] = bands[sym]["series"] in ("BE", "BZ")
    elif is_bse and bse and sym[:-3] in bse:
        facts["series"] = "BSE group " + bse[sym[:-3]]["group"]
        facts["t2t"] = bse[sym[:-3]]["group"] in data.BSE_T2T_GROUPS
    r["facts"] = facts
    # NSE's calendar never lists BSE-only shares, so for them "no events" would be a guess
    r["events"] = None if events is None or is_bse else [
        {"date": e["date"].isoformat(), "purpose": e["purpose"], "desc": e["desc"],
         "days": (e["date"] - now.date()).days} for e in events if e["symbol"] == sym]
    if r["events"] is None:
        r["warnings"].append("Results calendar nahi mila: results / board meeting ki taareekh khud check karo.")

    # ---- fundamentals
    rows = []
    if fund:
        q = fund["quarterly"]
        rm, nm_, em = dict(q.get("TotalRevenue", [])), dict(q.get("NetIncome", [])), dict(q.get("DilutedEPS", []))
        for d in sorted(set(rm) | set(nm_))[-6:]:
            ly = str(int(d[:4]) - 1) + d[4:]
            rows.append({"q": d, "revenue_cr": rm[d] / 1e7 if d in rm else None,
                         "profit_cr": nm_[d] / 1e7 if d in nm_ else None, "eps": em.get(d),
                         "profit_yoy": (nm_[d] / nm_[ly] - 1) * 100 if d in nm_ and nm_.get(ly, 0) > 0 else None,
                         "revenue_yoy": (rm[d] / rm[ly] - 1) * 100 if d in rm and rm.get(ly, 0) > 0 else None})
    r["fundamentals"] = rows

    # ---- the stock's own history: days that looked like today
    hb = bars[:-1] if partial else bars
    hc = [b.c for b in hb]
    he20, he50, he200 = ind.ema(hc, 20), ind.ema(hc, 50), ind.ema(hc, 200)
    hr14 = ind.rsi(hc, 14)
    _, _, hmh = ind.macd(hc)
    today_state = _state(len(hc) - 1, hc, he20, he50, he200, hr14, hmh) if len(hc) > 210 else None
    same_idx, all_idx = [], []
    if today_state:
        for i in range(len(hc) - 1 - fwd):
            s = _state(i, hc, he20, he50, he200, hr14, hmh)
            if s is None:
                continue
            all_idx.append(i)
            if s == today_state:
                same_idx.append(i)
    # windows `fwd` sessions apart, so each past case is a separate one (and the range is honest)
    same_ret = [(hc[i + fwd] / hc[i] - 1) * 100 for i in _spaced(same_idx, fwd)]
    all_ret = [(hc[i + fwd] / hc[i] - 1) * 100 for i in _spaced(all_idx, fwd)]
    r["history"] = {"fwd": fwd, "same": _summ(same_ret), "base": _summ(all_ret)}

    # ---- estimate for the user's amount
    est = {"amount": amount, "price": price}
    qty = int(amount // price) if price else 0
    est["qty"] = qty
    rates = cfg["charges"]
    if is_bse:
        group = bse[sym[:-3]]["group"] if bse and sym[:-3] in bse else None
        rates = charges.for_bse(rates, group)
        if not group:
            r["warnings"].append("BSE group pata nahi chala: charges BSE ke aam rate se, asli thode zyada ho sakte hain.")
    if qty < 1:
        est["error"] = "%s me is share ka 1 bhi share nahi aata (bhav %s)." % (core.inr(amount, 0), core.inr(price))
    else:
        # the trade plan itself (stop, target, rupees, odds) is r["pnl"] below: one plan for the
        # card, its plan text and the CLI. This part only spreads the past outcomes over the amount.
        inv = qty * price
        est["invested"] = inv
        dist = r["history"]["same"] if r["history"]["same"] and r["history"]["same"]["n"] >= 15 \
            else r["history"]["base"]
        scen = []
        if dist:
            for label, key in (("Bahut bura (10 me 1 baar)", "p10"), ("Bura (4 me 1 baar)", "p25"),
                               ("Aam taur par (median)", "median"), ("Achha (4 me 1 baar)", "p75"),
                               ("Bahut achha (10 me 1 baar)", "p90")):
                ret = dist[key]
                exit_px = price * (1 + ret / 100)
                _, ch, net = charges.trade_pnl("long", qty, price, exit_px, "CNC", rates)
                scen.append({"label": label, "ret_pct": ret, "pnl": net, "value": inv + net})
        est["scenarios"] = scen
        est["scenario_basis"] = "same" if dist is r["history"]["same"] else "base"
    r["estimate"] = est

    # ---- the profit / loss board: exactly the radar's maths, so a searched share and a
    # Top-5 share are always shown the same way (1 ATR stop, 2 ATR target, 5 sessions)
    from . import radar as _radar
    prof = _radar.profile(sym, bars, {b.t.date(): b.c for b in nifty}, cfg, now, filters=False)
    r["pnl"] = None
    r["_prof"] = prof
    if prof:
        m = _radar.money({"price": price, "atr": prof["atr"], "trade": prof["trade"], "days": prof["days"],
                          "bse": is_bse}, amount, rates, cfg.get("slippage_pct", 0))
        if m:
            m.update(trade=prof["trade"], basis=prof["basis"], hold=_radar.HOLD)
            r["pnl"] = m

    # ---- chart data (last ~250 sessions)
    k = max(0, len(bars) - 250)
    r["chart"] = {"d": [b.t.date().isoformat() for b in bars[k:]], "o": [b.o for b in bars[k:]],
                  "h": [b.h for b in bars[k:]], "l": [b.l for b in bars[k:]], "c": [b.c for b in bars[k:]],
                  "v": [b.v for b in bars[k:]], "e20": e20[k:], "e50": e50[k:], "e200": e200[k:]}
    r["guide"] = guide(r, cfg)
    return r


# ---------------------------------------------------------------- the guide

GOLDEN_RULES = [
    "Pehle bachao, phir kamao: ek trade me apni poonji ka 1-2% se zyada risk kabhi mat lo.",
    "Stop-loss trade lene se PEHLE tay karo, aur hit ho to bina bahas ke nikal jao.",
    "Trend ke saath chalo. Girte stock ko 'sasta' samajh kar mat pakdo (falling knife).",
    "Ghaate wale share me aur paisa daal kar average mat karo. Average sirf jeet rahe trade me.",
    "Results, budget ya badi khabar se pehle bada daav mat lagao: bhav gap kar sakta hai.",
    "Volume aur delivery % bhav ki chaal ko sach saabit karte hain. Bina volume ki tezi par bharosa kam.",
    "Profit ka kuch hissa target par book karo; baaki ke liye stop ko entry par le aao.",
    "Tip, Telegram, 'guaranteed return' se door raho. Apna plan, apna hisaab.",
]


def guide(r, cfg):
    """A senior market guide's view, written from the numbers. Rule-based: classic,
    time-tested principles, not a forecast."""
    t, n, est = r["trend"], r["numbers"], r["estimate"]
    price = r["price"]["last"]
    ev = [e for e in (r.get("events") or []) if 0 <= e["days"] <= 10]
    pts, plan = [], []
    res = r["levels"]["resistance"]
    sup = r["levels"]["support"]
    near_res = res and n["atr"] and (res[0]["p"] - price) < n["atr"]
    overheated = (n["rsi"] or 50) >= 75 or (n["ema50"] and price > n["ema50"] * 1.15)
    m = r.get("pnl") or {}              # the one plan the card, this text and the CLI all use
    st = m.get("trade")
    edge = st and st["n"] >= 15 and (st["avg_r"] or 0) > 0.05
    h = r["history"]["same"]

    if r.get("limited"):
        verdict, color = "DATA KAM HAI", "grey"
        head = "Is stock ka itihas free data me poora nahi hai. Bina data ke faisla mat lo."
    elif r["facts"]["t2t"]:
        verdict, color = "SIRF DELIVERY", "amber"
        head = "Trade-to-trade group: is share me intraday allowed nahi. Kam liquidity, saavdhani rakho."
    elif ev:
        verdict, color = "RUKO: RESULTS", "amber"
        head = "%s %s din me hai. Results se pehle naya daav jua jaisa hai; results ke baad ki chaal dekho." % (
            ev[0]["purpose"], ev[0]["days"] if ev[0]["days"] else "aaj")
    elif t["bias"] == "BEARISH":
        verdict, color = "AVOID / INTEZAAR", "red"
        head = "Trend neeche hai. Experienced log girte share me paisa nahi daalte; trend palatne ka intezaar karo."
    elif t["bias"] == "BULLISH" and overheated:
        verdict, color = "TEZ BHAAGA HUA", "amber"
        head = "Trend achha hai par share bahut tez bhaag chuka hai. Peechhe aane (pullback) par hi sochna."
    elif t["bias"] == "BULLISH" and near_res:
        verdict, color = "BREAKOUT KA INTEZAAR", "amber"
        head = "Trend achha hai, par Rs %.2f par rukawat hai. Uske upar daily close aaye tab sochna." % res[0]["p"]
    elif t["bias"] == "BULLISH" and edge:
        verdict, color = "KHARIDNE LAYAK ZONE", "green"
        head = "Trend upar hai aur is share ke apne itihas me aise halaat me plan ne fayda diya hai. " \
               "Stop-loss ke saath, chhote size se."
    elif t["bias"] == "BULLISH":
        verdict, color = "ACHHA, PAR SABOOT KAM", "amber"
        head = "Trend upar hai, lekin purane data me is plan ka fayda saaf nahi dikhta. Chhota size ya intezaar."
    else:
        verdict, color = "NEUTRAL / INTEZAAR", "grey"
        head = "Saaf disha nahi hai. Jab tak trend saaf na ho, paisa side me rakhna bhi ek position hai."

    # what the guide notices
    if r.get("events") is None:
        pts.append("Results calendar nahi mila: results / board meeting ki taareekh khud check karo. "
                   "Results se pehle daav jua jaisa hai.")
    if n["ema200"]:
        pts.append("Lambi muddat: bhav 200-din average (Rs %.2f) ke %s." % (
            n["ema200"], "upar hai, investors ka bharosa bana hua hai" if price > n["ema200"] else
            "neeche hai, bade investors abhi door hain"))
    if n["atr_pct"]:
        pts.append("Roz ki normal chaal Rs %.2f (%.1f%%). Stop isse kam rakhoge to roz ka shor hi stop hit kar dega."
                   % (n["atr"], n["atr_pct"]))
    if n["from_high_pct"] is not None:
        pts.append("52-hafte ke high se %.1f%% neeche, low se %.1f%% upar." % (n["from_high_pct"], n["from_low_pct"]))
    if r["delivery"]:
        dp = r["delivery"][0]["pct"]
        pts.append("Delivery %.0f%%: %s" % (dp, "zyada hai, log share ghar le ja rahe hain (asli kharid/bikri)"
                                            if dp >= 55 else "kam hai, zyada tar intraday ka khel" if dp < 35
                                            else "theek-thaak"))
    if n["rs_nifty"].get("3M") is not None:
        pts.append("Nifty ke mukable 3 mahine me %+.1f%%: %s." % (
            n["rs_nifty"]["3M"], "market se mazboot" if n["rs_nifty"]["3M"] > 0 else "market se kamzor"))
    f = [x for x in r["fundamentals"] if x["profit_yoy"] is not None]
    if f:
        pts.append("Pichhli quarter ka munafa saal-dar-saal %+.0f%%: %s." % (
            f[-1]["profit_yoy"], "business badh raha hai" if f[-1]["profit_yoy"] > 10 else
            "business dheema" if f[-1]["profit_yoy"] < 0 else "theek"))
    if h and h["n"] >= 15:
        pts.append("Pichhle 5 saal me jab chart aisa tha (%d din), %d session baad %.0f%% baar bhav upar tha." % (
            h["n"], r["history"]["fwd"], h["up_pct"]))
    if r["verify"].get("match") is False:
        pts.append("DHYAN: data aur %s me fark mila. Exchange ka number maano." % r["verify"]["source"])

    # the plan, in plain words
    if est.get("qty"):
        if m:
            plan.append("Agar lena hi ho: %d share, stop Rs %.2f (stop-loss order kharidte hi laga do), "
                        "target Rs %.2f, max %d session." % (m["qty"], m["stop"], m["target"], m["hold"]))
            plan.append("Stop par nuksan %s, target par munafa %s (charges aur slippage ke baad). Bhav gap kare "
                        "to nuksan isse zyada ho sakta hai." % (core.inr(-m["loss"], 0), core.inr(m["profit"], 0)))
        if sup:
            plan.append("Neeche sahara: Rs %.2f. Ye toota to share aur kamzor hoga." % sup[0]["p"])
        if res:
            plan.append("Upar rukawat: Rs %.2f. Iske upar volume ke saath close = mazbooti." % res[0]["p"])
    limit = cfg.get("risk_per_trade")
    if m and limit:
        loss = -m["loss"]
        plan.append("Aapki had: ek trade me max nuksan %s (trader/config.json). Is plan ka nuksan %s%s." % (
            core.inr(limit, 0), core.inr(loss, 0), " (had ke andar)" if loss <= limit
            else ": had se zyada hai, share kam lo ya chhod do"))
    return {"verdict": verdict, "color": color, "headline": head, "points": pts, "plan": plan,
            "rules": GOLDEN_RULES}


# ---------------------------------------------------------------- intraday + news for the web


class _A:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def intraday(sym, amount=10000.0, cfg=None):
    """Today's opening-range breakout status, plus the same rule on the last ~59
    sessions, sized to `amount` (no leverage), with charges and slippage."""
    cfg = cfg or core.load_config()
    sym = resolve(sym)
    if sym.endswith(".BO"):
        raise NSEError("intraday check needs NSE 5-minute data; this stock trades only on BSE")
    res, head, lines = entry.check(_A(symbol=sym, setup="orb", side="long", no_vwap=False, min_rvol=1.0), cfg)
    _, sessions = data.intraday(sym, "60d")
    _, dbars = data.daily(sym, "6mo")
    dmap = {b.t.date(): b for b in dbars}
    plan = {"setup": "orb", "side": "long", "stop_rule": "mid", "target_rule": "2R", "flat_by": cfg["flat_by"],
            "last_entry": cfg["entry_window"][1], "use_vwap": True, "min_rvol": 1.0}
    day = core.parse_date(res["day"])
    now = core.now_ist()
    # a session still in progress is not history yet
    cut = day if (day == now.date() and core.market_phase(now)[0] == "open") else day + datetime.timedelta(days=1)
    days, trades = backtest.history(plan, cfg, sessions, dmap, cut, 59)
    slip = cfg.get("slippage_pct", 0) / 100
    rows = []
    for t in trades:
        q = int(amount // t["entry"])
        if q < 1:
            continue
        x = t["exit"] if t["outcome"] == "target" else t["exit"] * (1 - slip)
        g, ch, net = charges.trade_pnl("long", q, t["entry"] * (1 + slip), x, "MIS", cfg["charges"])
        rows.append({"day": t["day"], "trigger": t["trigger"], "entry": t["entry"], "stop": t["stop"],
                     "target": t["target"], "outcome": t["outcome"], "exit": t["exit"],
                     "exit_time": t["exit_time"], "qty": q, "net": net})
    summ = None
    if rows:
        wins = [x for x in rows if x["net"] > 0]
        lo, hi = ind.wilson(len(wins), len(rows))
        summ = {"sessions": len(days), "fired": len(rows), "wins": len(wins), "win_pct": 100.0 * len(wins) / len(rows),
                "ci": [lo * 100, hi * 100], "avg": ind.mean([x["net"] for x in rows]),
                "total": sum(x["net"] for x in rows), "best": max(x["net"] for x in rows),
                "worst": min(x["net"] for x in rows),
                "target": sum(1 for x in rows if x["outcome"] == "target"),
                "stop": sum(1 for x in rows if x["outcome"] == "stop"),
                "flat": sum(1 for x in rows if x["outcome"] == "flat")}
    # "if you buy now": priced at the price now, and only while buying now still fits the plan
    today_plan, today_note = None, None
    if res.get("status") == "triggered" and res.get("levels"):
        e, s = res["entry"], core.to_tick(res["levels"]["mid"], "down")
        p = res.get("price") or e
        tg = e + 2 * (e - s)
        if not (day == now.date() and core.market_phase(now)[0] == "open"):
            today_note = "Market abhi band hai: ye breakout %s ka tha, ab is par nayi entry nahi." % res["day"]
        elif now.time() > core.parse_hhmm(cfg["entry_window"][1]):
            today_note = "Entry ka samay (%s tak) nikal gaya: aaj naya trade nahi." % cfg["entry_window"][1]
        elif p <= s:
            today_note = "Bhav %.2f stop %.2f tak aa chuka: aaj ka ye trade khatam." % (p, s)
        elif p >= tg:
            today_note = "Bhav %.2f target %.2f paar kar chuka: ab peechha mat karo." % (p, tg)
        else:
            q = int(amount // p)
            if q >= 1:
                t2 = core.to_tick(p + 2 * (p - s), "down")
                _, _, ns = charges.trade_pnl("long", q, p * (1 + slip), s * (1 - slip), "MIS", cfg["charges"])
                _, _, nt = charges.trade_pnl("long", q, p * (1 + slip), t2, "MIS", cfg["charges"])
                today_plan = {"entry": p, "stop": s, "target": t2, "qty": q, "loss": ns, "profit": nt,
                              "trigger_entry": e, "moved_pct": (p / e - 1) * 100}
    return {"symbol": sym, "status": res, "head": head, "lines": lines, "history": summ,
            "trades": rows[-15:], "today_plan": today_plan, "today_note": today_note, "amount": amount,
            "rule": "ORB: 09:15-09:30 range, entry on first 5-min close above it and VWAP, stop at range "
                    "middle, target 2x risk, exit by %s" % cfg["flat_by"]}


def _web_link(url):
    """Only http(s) links from a feed are passed on to the page."""
    return url if str(url or "").lower().startswith(("https://", "http://")) else ""


def news(sym, hours=48):
    sym = resolve(sym)
    now = core.now_ist()
    out = {"symbol": sym, "events": [], "filings": [], "headlines": []}
    if not sym.endswith(".BO"):
        ev = data.events_for(sym, 30)
        if ev is None:
            # a failed calendar is not the same as "no results coming"
            out["events"] = None
            out["events_error"] = "NSE ka results calendar abhi nahi mila. Results ki taareekh khud check karo."
        else:
            out["events"] = [{"date": e["date"].isoformat(), "purpose": e["purpose"], "desc": e["desc"]}
                             for e in ev]
        try:
            for a in data.announcements(sym, (now - datetime.timedelta(hours=hours)).date(), now.date()):
                out["filings"].append({"time": a["time"].strftime("%d %b %H:%M"), "subject": a["subject"],
                                       "text": a["text"][:300], "link": _web_link(a["link"]),
                                       "tags": news_mod.tags(a["subject"] + " " + a["text"])})
        except NSEError as e:
            out["filings_error"] = str(e)
        q = data.news_query(sym)
    else:
        out["events"] = None
        out["events_error"] = "Ye share sirf BSE par hai: iske results ki taareekh bseindia.com par check karo."
        nm = next((x["n"] for x in data.symbol_master() if x["s"] == sym), sym[:-3])
        q = '"%s"' % nm
    try:
        for it in data.google_news(q, hours)[:20]:
            out["headlines"].append({"time": it["time"].strftime("%d %b %H:%M"), "title": it["title"],
                                     "source": it["source"], "link": _web_link(it["link"]),
                                     "tags": news_mod.tags(it["title"])})
    except Exception as e:
        out["headlines_error"] = str(e)
    out["query"] = q
    return out
