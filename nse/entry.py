"""Entry timer: is the setup waiting, triggered or expired, bar by bar."""

import datetime
import sys
import time

from . import core, ind, live, setups
from .core import num, pct

OR_LAST_BAR = datetime.time(9, 25)


def check(args, cfg, now=None):
    now = now or core.now_ist()
    ss = live.load(args.symbol, now)
    last_entry = core.parse_hhmm(cfg["entry_window"][1])
    lv = setups.levels(args.setup, ss.bars, ss.day_open, ss.prev_day)
    res = {"symbol": ss.symbol, "setup": args.setup, "side": args.side, "day": ss.day.isoformat(),
           "use_vwap": not args.no_vwap, "min_rvol": args.min_rvol, "as_of": now.isoformat()}
    label = core.mode_label(ss.day, now)
    head = "%s %s %s, %s (%s)" % (ss.symbol, args.setup.upper(), args.side, ss.day.isoformat(), label)
    if not ss.bars:
        res["status"] = "not-open"
        return res, head, ["No completed bars yet. Opening range is 09:15-09:30 IST."]
    price = ss.bars[-1].c
    res.update(price=price, last_bar=ss.bars[-1].t.strftime("%H:%M"))
    lines = []
    if lv:
        res["levels"] = {"hi": lv["hi"], "lo": lv["lo"], "mid": lv["mid"]}
        name = "opening range" if args.setup == "orb" else "yesterday's range"
        lines.append("%s %s - %s (mid %s)%s" % (name.capitalize(), num(lv["lo"]), num(lv["hi"]), num(lv["mid"]),
                                               "  incl. official open %s" % num(ss.day_open)
                                               if args.setup == "orb" and ss.day_open else ""))
    if not lv or (args.setup == "orb" and ss.bars[-1].t.time() < OR_LAST_BAR):
        res["status"] = "forming"
        lines.append("RANGE FORMING: wait for the 09:25 bar to close (09:30).")
        return res, head, lines
    trig = setups.find_trigger(ss.bars, lv, args.side, last_entry, not args.no_vwap, ss.history, args.min_rvol)
    if trig:
        i, tb, vw = trig
        rv = setups.rel_volume(tb, ss.history)
        res.update(status="triggered", trigger_time=tb.t.strftime("%H:%M"), entry=tb.c, vwap=vw, rvol=rv,
                   trigger_bar={"o": tb.o, "h": tb.h, "l": tb.l, "c": tb.c, "v": tb.v})
        lines.append("TRIGGERED at the %s bar: close %s %s %s, VWAP %s, volume %sx normal." % (
            tb.t.strftime("%H:%M"), num(tb.c), "above" if args.side == "long" else "below",
            num(lv["hi"] if args.side == "long" else lv["lo"]), num(vw), num(rv, 1)))
        move = (price / tb.c - 1) * 100 * (1 if args.side == "long" else -1)
        lines.append("Price now %s (%s from the trigger close)." % (num(price), pct(move)))
        if abs(move) > 0.6:
            lines.append("! It has moved %.1f%% since: chasing worsens your stop distance. Re-plan from the "
                         "current price or skip." % abs(move))
        if i < len(ss.bars) - 1:
            lines.append("  (trigger was %d bars ago)" % (len(ss.bars) - 1 - i))
        lines.append("Next: python -m nse plan --write")
        return res, head, lines
    if ss.bars[-1].t.time() >= last_entry or (not ss.live and ss.day < now.date()) \
            or (ss.day == now.date() and now.time() > last_entry):
        res["status"] = "expired"
        lines.append("EXPIRED: no confirmed breakout before %s. No trade." % cfg["entry_window"][1])
        return res, head, lines
    vw = ind.vwap(ss.bars)[-1]
    lvl = lv["hi"] if args.side == "long" else lv["lo"]
    res.update(status="waiting", level=lvl, vwap=vw)
    lines.append("WAITING: price %s, needs a 5-min close %s %s%s%s." % (
        num(price), "above" if args.side == "long" else "below", num(lvl),
        "" if args.no_vwap else " and %s VWAP %s" % ("above" if args.side == "long" else "below", num(vw)),
        " on %.1fx+ volume" % args.min_rvol if args.min_rvol else ""))
    lines.append("Distance to level: %s." % pct((lvl / price - 1) * 100))
    return res, head, lines


def run(args):
    cfg = core.load_config()
    if args.side == "short" and not cfg["allow_short"]:
        print("Note: shorts are off in trader/config.json (allow_short). Checking anyway.")
    if args.action == "check":
        res, head, lines = check(args, cfg)
        print(core.hr(head))
        for l in lines:
            print(l)
        core.write_json(core.trader_path("entry.json"), res)
        return
    # watch
    print("Watching %s every %ds. Ctrl+C to stop." % (args.symbol.upper(), args.every))
    last = None
    while True:
        res, head, lines = check(args, cfg)
        st = res.get("status")
        if st != last:
            print(core.hr("%s  %s" % (core.now_ist().strftime("%H:%M:%S"), head)))
            for l in lines:
                print(l)
            last = st
        else:
            print("%s %s price %s" % (core.now_ist().strftime("%H:%M:%S"), st, num(res.get("price"))))
        sys.stdout.flush()
        if st in ("triggered", "expired"):
            core.write_json(core.trader_path("entry.json"), res)
            print("Saved trader/entry.json")
            if st == "triggered":
                _ring()
            return
        if core.market_phase()[0] == "closed" or core.is_replay():
            print("Market is not open; stopping the watch.")
            return
        time.sleep(max(10, args.every))


def _ring():
    try:
        import winsound
        for _ in range(3):
            winsound.Beep(1200, 250)
    except Exception:
        print("\a", end="")
