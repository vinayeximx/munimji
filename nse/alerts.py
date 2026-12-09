"""Price and time alerts (trader/alerts.json). `watch` beeps when one fires."""

import sys
import time

from . import core, data
from .core import num, NSEError


def _path():
    return core.trader_path("alerts.json")


def _load():
    return core.read_json(_path(), []) or []


def _price(sym):
    if core.is_replay():
        from . import live
        return live.load(sym).bars[-1].c
    meta, bars = data.chart(sym, "1m", "1d", ttl=15)
    p = meta.get("regularMarketPrice")
    return p if p else (bars[-1].c if bars else None)


def _ring():
    try:
        import winsound
        for _ in range(3):
            winsound.Beep(1500, 300)
    except Exception:
        print("\a", end="")


def check(alerts, now):
    fired = []
    prices = {}
    for a in alerts:
        if a.get("fired") or a.get("day") != now.date().isoformat():
            continue
        if a["kind"] == "at":
            if now.time() >= core.parse_hhmm(a["level"]):
                a["fired"] = now.strftime("%H:%M:%S")
                fired.append(a)
            continue
        if a["symbol"] not in prices:
            try:
                prices[a["symbol"]] = _price(a["symbol"])
            except NSEError as e:
                print("  %s: %s" % (a["symbol"], e))
                prices[a["symbol"]] = None
        p = prices[a["symbol"]]
        if p is None:
            continue
        if (a["kind"] == "above" and p >= a["level"]) or (a["kind"] == "below" and p <= a["level"]):
            a["fired"] = now.strftime("%H:%M:%S")
            a["price"] = p
            fired.append(a)
    return fired, prices


def _show(a):
    lvl = a["level"] if a["kind"] == "at" else num(a["level"])
    return "%-10s %-5s %-8s %s%s" % (a["symbol"], a["kind"], lvl, a.get("note", ""),
                                    "  [fired %s%s]" % (a["fired"], " @ %s" % num(a["price"]) if a.get("price") else "")
                                    if a.get("fired") else "")


def run(args):
    now = core.now_ist()
    alerts = _load()
    if args.action == "add":
        new = []
        if args.from_plan:
            plan = core.read_json(core.trader_path("plan.json"))
            if not plan:
                raise NSEError("no trader/plan.json")
            s, long = plan["symbol"], plan["side"] == "long"
            new += [{"symbol": s, "kind": "below" if long else "above", "level": plan["stop"], "note": "STOP: exit now"},
                    {"symbol": s, "kind": "above" if long else "below", "level": plan["target"],
                     "note": "TARGET: take profit"},
                    {"symbol": s, "kind": "at", "level": plan["flat_by"], "note": "FLAT BY: close the position"}]
        else:
            if not args.symbol:
                raise NSEError("alerts add SYMBOL --above P | --below P | --at HH:MM")
            s = data.clean_symbol(args.symbol)
            if args.above is not None:
                new.append({"symbol": s, "kind": "above", "level": args.above, "note": args.note})
            if args.below is not None:
                new.append({"symbol": s, "kind": "below", "level": args.below, "note": args.note})
            if args.at:
                core.parse_hhmm(args.at)
                new.append({"symbol": s, "kind": "at", "level": args.at, "note": args.note})
            if not new:
                raise NSEError("give --above, --below or --at")
        for a in new:
            a["day"] = now.date().isoformat()
            alerts.append(a)
            print("added  " + _show(a))
        core.write_json(_path(), alerts)
        return
    if args.action == "clear":
        core.write_json(_path(), [])
        print("alerts cleared")
        return
    if args.action == "list":
        if not alerts:
            print("no alerts")
        for a in alerts:
            print(("today  " if a["day"] == now.date().isoformat() else a["day"] + " ") + _show(a))
        return
    if args.action == "check":
        fired, prices = check(alerts, now)
        core.write_json(_path(), alerts)
        for s, p in prices.items():
            print("%s last %s" % (s, num(p)))
        for a in fired:
            print("FIRED  " + _show(a))
        if fired:
            _ring()
        elif not any(not a.get("fired") and a["day"] == now.date().isoformat() for a in alerts):
            print("no open alerts for today")
        return
    # watch
    print("Watching alerts every %ds. Ctrl+C to stop." % args.every)
    while True:
        now = core.now_ist()
        fired, prices = check(alerts, now)
        core.write_json(_path(), alerts)
        print("%s  %s" % (now.strftime("%H:%M:%S"), "  ".join("%s %s" % (s, num(p)) for s, p in prices.items())))
        for a in fired:
            print(">>> FIRED  " + _show(a))
            _ring()
        sys.stdout.flush()
        if not any(not a.get("fired") and a["day"] == now.date().isoformat() for a in alerts):
            print("all of today's alerts have fired")
            return
        if core.market_phase(now)[0] == "closed":
            print("market closed; stopping")
            return
        time.sleep(max(10, args.every))
