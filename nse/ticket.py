"""Order ticket: exactly what to place in your broker app. Nothing is sent
anywhere; you place the orders yourself."""

import datetime

from . import core, size
from .core import inr, num, NSEError


def run(args):
    cfg = core.load_config()
    book = core.read_json(core.trader_path("orders.json"))
    if not book or not book.get("orders"):
        raise NSEError("no trader/orders.json. Run `python -m nse size --write` first")
    risk = {r["id"]: r for r in (book.get("risk") or [])}
    now = core.now_ist()
    for o in book["orders"]:
        r = risk.get(o["id"])
        problems = []
        if size.order_hash(o) != o["id"]:
            problems.append("order changed after sizing")
        if not r:
            problems.append("risk check not run")
        elif r["status"] != "PASS":
            problems.append("risk check said BLOCK: " + "; ".join(
                c["check"] for c in r["checks"] if c["status"] == "BLOCK"))
        else:
            age = now - datetime.datetime.fromisoformat(r["at"])
            if core.market_phase(now)[0] == "open" and age > datetime.timedelta(minutes=15):
                problems.append("risk check is %d minutes old; run it again" % (age.total_seconds() // 60))
        ready = not problems
        buy = o["side"] == "long"
        print(core.hr("%s  %s" % ("READY" if ready else "NOT READY", o["symbol"])))
        for p in problems:
            print("  x " + p)
        print("Exchange NSE | Product: Intraday (MIS) | Qty %d | Day %s" % (o["qty"], o["day"]))
        print("1. %s %d %s  LIMIT %s   (do not chase: skip if price is already past %s)" % (
            "BUY " if buy else "SELL", o["qty"], o["symbol"], num(o["entry"]),
            num(o["entry"] * (1.002 if buy else 0.998))))
        print("2. After it fills: %s %d  SL-M  trigger %s   <- your stop, place it immediately" % (
            "SELL" if buy else "BUY ", o["qty"], num(o["stop"])))
        print("3. Also:           %s %d  LIMIT %s            <- your target" % (
            "SELL" if buy else "BUY ", o["qty"], num(o["target"])))
        print("   When one of 2 or 3 fills, CANCEL the other at once, or you will open a new position.")
        print("4. If still open at %s IST: exit at market. Broker auto square-off (~15:25) costs a fee."
              % o["flat_by"])
        print("Money: at stop %s, at target %s (charges included). Breakeven %s." % (
            inr(o["loss_at_stop_net"]), inr(o["profit_at_target_net"]), num(o["breakeven"])))
        print("After the trade: python -m nse journal add --symbol %s --side %s --qty %d --entry <fill> "
              "--exit <fill> --setup %s" % (o["symbol"], o["side"], o["qty"], o["setup"]))
        if not ready:
            print("Do not place this order until the problems above are fixed.")
