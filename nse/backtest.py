"""Time machine for the plan in trader/plan.json.

1. History: the same rule (setup, side, stop rule, target in R, flat time,
   VWAP and volume filters) re-run on each of the last ~59 real sessions,
   with charges and slippage. This is the honest track record.
2. Simulation: the rest of today replayed 10,000 times, each 5-minute candle
   drawn from this stock's own candles at that time of day over those
   sessions, scaled to today's volatility. Seeded, so anyone can repeat it.

Both are about the past. Neither is a forecast.
"""

import datetime
import random

from . import charges, core, data, ind, setups, size
from .core import inr, num, NSEError

STEP = datetime.timedelta(minutes=5)


def _rules(plan):
    """Rules that can be re-applied to other days: a fixed stop price becomes a percent,
    a fixed target price becomes a multiple of risk."""
    sr, tr = str(plan["stop_rule"]), str(plan["target_rule"]).lower()
    try:
        float(sr)
        fixed_stop = True
    except ValueError:
        fixed_stop = False
    if fixed_stop or not tr.endswith("r"):
        entry, stop, target = plan["entry"], plan["stop"], plan["target"]
        risk = abs(entry - stop)
        if fixed_stop:
            sr = "pct:%.4f" % (risk / entry * 100)
        if not tr.endswith("r"):
            tr = "%.4fR" % (abs(target - entry) / risk)
    return sr, tr


def _net_r(side, entry, stop, outcome, exit_px, cfg):
    """Net result in R for one trade sized by the user's rules."""
    qty, _ = size.qty_for(side, entry, stop, cfg)
    if qty < 1:
        qty = 1
    slip = cfg.get("slippage_pct", 0) / 100
    sgn = 1 if side == "long" else -1
    e_fill = entry * (1 + sgn * slip)
    x_fill = exit_px if outcome == "target" else exit_px * (1 - sgn * slip)
    _, ch, net = charges.trade_pnl(side, qty, e_fill, x_fill, "MIS", cfg["charges"])
    risk_rs = abs(entry - stop) * qty
    return net / risk_rs, net, ch, qty


def history(plan, cfg, sessions, dmap, plan_day, n_days):
    side = plan["side"]
    sr, tr = _rules(plan)
    flat_by, last_entry = core.parse_hhmm(plan["flat_by"]), core.parse_hhmm(plan["last_entry"])
    all_days = [d for d in sessions if d < plan_day]
    days = all_days[-n_days:]
    dlist = sorted(dmap)
    trades = []
    for d in days:
        prior = [sessions[x] for x in all_days if x < d][-20:]
        prev = [x for x in dlist if x < d]
        r = setups.run_rule_on_day(sessions[d], plan["setup"], side, sr, tr, flat_by, last_entry,
                                   dmap[d].o if d in dmap else None, dmap[prev[-1]] if prev else None,
                                   plan.get("use_vwap", True), prior, plan.get("min_rvol"))
        if r:
            r["r_net"], r["net"], r["charges"], r["qty"] = _net_r(side, r["entry"], r["stop"], r["outcome"],
                                                                 r["exit"], cfg)
            trades.append(r)
    return days, trades


def simulate(plan, cfg, sessions, plan_day, n_days, sims, seed, vol_scale=True):
    side, entry, stop, target = plan["side"], plan["entry"], plan["stop"], plan["target"]
    flat_by = core.parse_hhmm(plan["flat_by"])
    days = [d for d in sessions if d < plan_day][-n_days:]
    # start from the trigger bar, or (not triggered yet) from the last bar the plan saw
    start = plan.get("trigger_time") or plan.get("as_of_bar") or "09:25"
    start_t = core.parse_hhmm(start)
    today = sessions.get(plan_day, [])
    slots, t = [], datetime.datetime.combine(plan_day, start_t) + STEP
    while t.time() <= flat_by:
        slots.append(t.time())
        t += STEP
    if not slots:
        raise NSEError("no time left between the entry (%s) and flat-by (%s)" % (start_t, plan["flat_by"]))
    # relative candles per time slot: (o, h, l, c) / previous bar's close
    rel = {s: [] for s in slots}
    absmove = {}
    for d in days:
        bars = sessions[d]
        for a, b in zip(bars, bars[1:]):
            if b.t - a.t != STEP:
                continue
            k = b.t.time()
            if k in rel:
                rel[k].append((b.o / a.c, b.h / a.c, b.l / a.c, b.c / a.c))
            absmove.setdefault(k, []).append(abs(b.c / a.c - 1))
    missing = [s for s in slots if not rel[s]]
    if missing:
        raise NSEError("no history for %d time slots (e.g. %s)" % (len(missing), missing[0]))
    scale = 1.0
    if vol_scale:
        tm = [abs(b.c / a.c - 1) for a, b in zip(today, today[1:])
              if b.t - a.t == STEP and b.t.time() <= start_t and b.t.time() in absmove]
        hm = [ind.mean(absmove[b.t.time()]) for a, b in zip(today, today[1:])
              if b.t - a.t == STEP and b.t.time() <= start_t and b.t.time() in absmove]
        if len(tm) >= 2 and sum(hm) > 0:
            scale = min(2.0, max(0.5, sum(tm) / sum(hm)))
    rng = random.Random(seed)
    long = side == "long"
    counts = {"target": 0, "stop": 0, "flat": 0}
    flat_r = []
    risk = abs(entry - stop)
    table = [[tuple(1 + scale * (x - 1) for x in c) for c in rel[s]] for s in slots]
    for _ in range(sims):
        p = entry
        out = None
        for opts in table:
            o, h, l, c = rng.choice(opts)
            bo, bh, bl = p * o, p * h, p * l
            if long:
                if bo <= stop or bl <= stop:
                    out = "stop"
                    break
                if bo >= target or bh >= target:
                    out = "target"
                    break
            else:
                if bo >= stop or bh >= stop:
                    out = "stop"
                    break
                if bo <= target or bl <= target:
                    out = "target"
                    break
            p = p * c
        if out is None:
            counts["flat"] += 1
            flat_r.append(((p - entry) if long else (entry - p)) / risk)
        else:
            counts[out] += 1
    return {"slots": len(slots), "start": start_t.strftime("%H:%M"), "scale": scale, "counts": counts,
            "flat_r_mean": ind.mean(flat_r) or 0.0, "sims": sims, "seed": seed, "days": len(days)}


def run(args):
    cfg = core.load_config()
    plan = core.read_json(core.trader_path("plan.json"))
    if not plan:
        raise NSEError("no trader/plan.json. Run `python -m nse plan SYMBOL --write` first")
    sym, side = plan["symbol"], plan["side"]
    plan_day = core.parse_date(plan["day"])
    _, sessions = data.intraday(sym, "60d")
    _, dbars = data.daily(sym, "6mo")
    dmap = {b.t.date(): b for b in dbars}
    entry, stop, target = plan["entry"], plan["stop"], plan["target"]
    rr = abs(target - entry) / abs(entry - stop)

    print(core.hr("Time machine: %s %s %s, %s" % (sym, plan["setup"].upper(), side, plan["day"])))
    print("Plan: entry %s, stop %s, target %s (%.2fR), flat by %s" % (
        num(entry), num(stop), num(target), rr, plan["flat_by"]))

    # costs in R for this exact trade
    q, _ = size.qty_for(side, entry, stop, cfg)
    q = max(q, 1)
    r_stop, n_stop, _, _ = _net_r(side, entry, stop, "stop", stop, cfg)
    r_tgt, n_tgt, _, _ = _net_r(side, entry, stop, "target", target, cfg)
    be = (-r_stop) / (r_tgt - r_stop) if r_tgt > r_stop else None
    print("With %d shares: stop = %s net (%.2fR), target = %s net (%.2fR). Breakeven win rate %.0f%%." % (
        q, inr(n_stop), r_stop, inr(n_tgt), r_tgt, (be or 0) * 100))

    # ---- 1. history
    days, trades = history(plan, cfg, sessions, dmap, plan_day, args.days)
    print()
    print(core.hr("1. Same rule on the last %d real sessions" % len(days)))
    hist = None
    if not trades:
        print("The rule never fired in %d sessions. No track record." % len(days))
    else:
        w = [t for t in trades if t["outcome"] == "target"]
        l = [t for t in trades if t["outcome"] == "stop"]
        f = [t for t in trades if t["outcome"] == "flat"]
        wins_net = [t for t in trades if t["net"] > 0]
        lo, hi = ind.wilson(len(wins_net), len(trades))
        exp_r = ind.mean([t["r_net"] for t in trades])
        gp = sum(t["net"] for t in trades if t["net"] > 0)
        gl = -sum(t["net"] for t in trades if t["net"] < 0)
        streak = cur = 0
        for t in trades:
            cur = cur + 1 if t["net"] < 0 else 0
            streak = max(streak, cur)
        print("Fired %d times: %d target, %d stop, %d flat at %s." % (len(trades), len(w), len(l), len(f),
                                                                     plan["flat_by"]))
        print("Profitable after charges: %d of %d = %.0f%%  (95%% range %.0f-%.0f%%)" % (
            len(wins_net), len(trades), 100.0 * len(wins_net) / len(trades), lo * 100, hi * 100))
        print("Average result %+.2fR per trade = %s; profit factor %s; worst losing streak %d" % (
            exp_r, inr(ind.mean([t["net"] for t in trades])), num(gp / gl if gl else None), streak))
        print("Total over the period: %s (sized by your rules each day)" % inr(sum(t["net"] for t in trades)))
        if args.days and len(trades) <= 12:
            for t in trades:
                print("   %s %s entry %s -> %s %s at %s  %s" % (t["day"], t["trigger"], num(t["entry"]),
                                                             t["outcome"], num(t["exit"]), t["exit_time"],
                                                             inr(t["net"])))
        hist = {"fired": len(trades), "sessions": len(days), "target": len(w), "stop": len(l), "flat": len(f),
                "win_pct": 100.0 * len(wins_net) / len(trades), "ci": [lo * 100, hi * 100], "exp_r": exp_r,
                "total": sum(t["net"] for t in trades)}

    # ---- 2. simulation
    print()
    sim = simulate(plan, cfg, sessions, plan_day, args.days, args.sims, args.seed, not args.no_vol_scale)
    c = sim["counts"]
    n = float(sim["sims"])
    print(core.hr("2. Rest of the session replayed %d times" % sim["sims"]))
    print("From the %s bar to %s: %d five-minute candles, each drawn from this stock's own candles" % (
        sim["start"], plan["flat_by"], sim["slots"]))
    print("at that time of day over %d sessions; volatility scaled x%.2f to match today. Seed %d." % (
        sim["days"], sim["scale"], sim["seed"]))
    print("Target first %.1f%% | stop first %.1f%% | still open at %s %.1f%% (avg %+.2fR)" % (
        c["target"] / n * 100, c["stop"] / n * 100, plan["flat_by"], c["flat"] / n * 100, sim["flat_r_mean"]))
    exp_sim = (c["target"] * r_tgt + c["stop"] * r_stop) / n + c["flat"] / n * sim["flat_r_mean"]
    print("Expected result per trade after charges: %+.2fR = %s" % (exp_sim, inr(exp_sim * abs(n_stop / r_stop))))
    print("(The random draws assume no trend: the simulation shows the spread of outcomes, not an edge.)")

    # ---- verdict
    print()
    print(core.hr("Verdict"))
    if hist is None or hist["fired"] < 10:
        verdict = "NOT ENOUGH HISTORY"
        print("NOT ENOUGH HISTORY: the rule fired %d times. Too few to trust any win rate." % (
            hist["fired"] if hist else 0))
    elif hist["exp_r"] > 0.05 and hist["ci"][0] / 100 > (be or 1):
        verdict = "EDGE"
        print("EDGE IN PAST DATA: positive after charges, and even the low end of the win-rate range")
        print("beats the %.0f%% breakeven. Still only %d trades: size small." % ((be or 0) * 100, hist["fired"]))
    elif hist["exp_r"] > 0.05:
        verdict = "MAYBE"
        print("MAYBE: positive after charges over %d trades, but the win-rate range (%.0f-%.0f%%)" % (
            hist["fired"], hist["ci"][0], hist["ci"][1]))
        print("includes the %.0f%% breakeven, so it could be luck." % ((be or 0) * 100))
    else:
        verdict = "NO EDGE"
        print("NO EDGE: this rule lost money (or broke even) after charges on this stock recently. Skip it")
        print("or change the rule.")
    print("Past results do not guarantee future results.")
    if args.write:
        plan["backtest"] = {"history": hist, "sim": {"target_pct": c["target"] / n * 100,
                                                     "stop_pct": c["stop"] / n * 100,
                                                     "flat_pct": c["flat"] / n * 100, "exp_r": exp_sim,
                                                     "scale": sim["scale"], "seed": sim["seed"]},
                            "breakeven_win": be, "verdict": verdict, "at": core.now_ist().isoformat()}
        core.write_json(core.trader_path("plan.json"), plan)
        print("Saved to trader/plan.json.  Next: python -m nse size --write")
