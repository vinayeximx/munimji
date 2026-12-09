"""Exit planner: stop, target and flat-by time, decided before the entry."""

from . import core, data, live, setups
from .core import num, pct, NSEError


def run(args):
    cfg = core.load_config()
    ent = core.read_json(core.trader_path("entry.json"), {}) or {}
    sym = (args.symbol or ent.get("symbol") or "").upper()
    if not sym:
        raise NSEError("give a symbol, or run `python -m nse entry check SYMBOL` first")
    now = core.now_ist()
    ss = live.load(sym, now)
    use_entry = ent if ent.get("symbol") == sym and ent.get("day") == ss.day.isoformat() else {}
    if not args.symbol and not use_entry:
        raise NSEError("trader/entry.json is from another session (%s %s). Run entry check again "
                       "or give the symbol." % (ent.get("symbol"), ent.get("day")))
    if use_entry and args.setup and args.setup != use_entry.get("setup"):
        use_entry = {}
    setup = args.setup or use_entry.get("setup") or "orb"
    side = args.side or use_entry.get("side") or "long"
    lv = setups.levels(setup, ss.bars, ss.day_open, ss.prev_day)
    if not lv:
        raise NSEError("no %s levels for %s yet" % (setup, sym))

    trig_bar = None
    if args.entry is not None:
        entry, src = args.entry, "your price"
    elif use_entry.get("status") == "triggered" and use_entry.get("day") == ss.day.isoformat():
        entry, src = use_entry["entry"], "trigger close %s" % use_entry["trigger_time"]
        tb = use_entry.get("trigger_bar")
        if tb:
            trig_bar = data.Bar(None, tb["o"], tb["h"], tb["l"], tb["c"], tb["v"])
    else:
        entry = lv["hi"] if side == "long" else lv["lo"]
        src = "the breakout level (not triggered yet)"
    stop_rule = args.stop or setups.DEFAULT_STOP[setup]
    if stop_rule == "bar" and trig_bar is None:
        stop_rule = "mid"
    atr5 = setups.intraday_atr(ss.history[-1] + ss.bars if ss.history else ss.bars) \
        if stop_rule.startswith("atr:") else None
    stop = setups.stop_price(stop_rule, side, entry, lv, trig_bar, atr5)
    sgn = 1 if side == "long" else -1
    if sgn * (entry - stop) <= 0:
        raise NSEError("stop %s is on the wrong side of entry %s for a %s" % (num(stop), num(entry), side))
    target = setups.target_price(args.target, side, entry, stop)
    if sgn * (target - entry) <= 0:
        raise NSEError("target %s is on the wrong side of entry %s" % (num(target), num(entry)))
    flat_by = args.flat_by or cfg["flat_by"]
    core.parse_hhmm(flat_by)
    risk = abs(entry - stop)
    rr = abs(target - entry) / risk

    print(core.hr("Plan: %s %s %s (%s)" % (sym, setup.upper(), side, core.mode_label(ss.day, now))))
    print("Entry   %s  (%s)" % (num(entry), src))
    print("Stop    %s  (%s)  risk %s/share = %s" % (num(stop), stop_rule, num(risk), pct(-risk / entry * 100)))
    print("Target  %s  (%s)  reward %s/share = %s   reward:risk %.2f" % (
        num(target), args.target, num(abs(target - entry)), pct(abs(target - entry) / entry * 100), rr))
    print("Flat by %s IST whatever happens (broker auto square-off is ~15:25 with a fee)" % flat_by)
    warn = []
    if risk / entry * 100 < 0.15:
        warn.append("stop is only %.2f%% away: normal noise can hit it, and charges become a big part "
                    "of the risk" % (risk / entry * 100))
    if risk / entry * 100 > 3:
        warn.append("stop is %.1f%% away: wide for a day trade, size will be small" % (risk / entry * 100))
    if rr < cfg["min_reward_risk"]:
        warn.append("reward:risk %.2f is under your minimum %.1f" % (rr, cfg["min_reward_risk"]))
    for w in warn:
        print("! " + w)
    plan = {"symbol": sym, "setup": setup, "side": side, "day": ss.day.isoformat(), "entry": entry,
            "entry_source": src, "stop": stop, "target": target, "stop_rule": stop_rule,
            "target_rule": args.target, "flat_by": flat_by, "last_entry": cfg["entry_window"][1],
            "use_vwap": use_entry.get("use_vwap", True), "min_rvol": use_entry.get("min_rvol", 1.0),
            "trigger_time": use_entry.get("trigger_time"),
            "as_of_bar": ss.bars[-1].t.strftime("%H:%M") if ss.bars else None, "levels": {k: lv[k] for k in ("hi", "lo", "mid")},
            "created": now.isoformat()}
    if args.write:
        core.write_json(core.trader_path("plan.json"), plan)
        print("Saved trader/plan.json.  Next: python -m nse backtest")
    else:
        print("(add --write to save it)")
