"""Trade journal (trader/journal.csv): your real results after charges."""

import csv
import datetime
import os
import sys

from . import charges, core, ind
from .core import inr, NSEError

FIELDS = ["date", "symbol", "side", "product", "qty", "entry", "exit", "gross", "charges", "net",
          "setup", "note"]


def _path():
    return core.trader_path("journal.csv")


def load():
    p = _path()
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    good = []
    for n, r in enumerate(rows, 2):
        try:    # rows logged as 24-10-2026 still count for that day
            r["date"] = core.parse_date(r["date"]).isoformat()
        except (NSEError, AttributeError):
            pass
        try:
            r["qty"] = int(float(r["qty"]))
            for k in ("entry", "exit", "gross", "charges", "net"):
                r[k] = float(r[k])
        except (TypeError, ValueError, KeyError):
            # one damaged line must not stop the risk check; say which line to fix
            print("journal.csv line %d is damaged and was skipped: %s" % (n, dict(r)), file=sys.stderr)
            continue
        good.append(r)
    return good


def today_summary(day=None):
    day = (day or core.today_ist()).isoformat()
    rows = [r for r in load() if r["date"] == day]
    return len(rows), sum(r["net"] for r in rows)


def run(args):
    cfg = core.load_config()
    if args.action == "add":
        for k in ("symbol", "qty", "entry", "exit"):
            if getattr(args, k) is None:
                raise NSEError("journal add needs --symbol --qty --entry --exit")
        g, ch, net = charges.trade_pnl(args.side, args.qty, args.entry, args.exit, args.product, cfg["charges"])
        day = core.parse_date(args.date) if args.date else core.today_ist()
        row = {"date": day.isoformat(), "symbol": args.symbol.upper(),
               "side": args.side, "product": args.product, "qty": args.qty, "entry": args.entry,
               "exit": args.exit, "gross": round(g, 2), "charges": round(ch, 2), "net": round(net, 2),
               "setup": args.setup, "note": args.note}
        new = not os.path.exists(_path())
        os.makedirs(core.TRADER, exist_ok=True)
        with open(_path(), "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow(row)
        print("Logged %s %s %d @ %s -> %s: gross %s, charges %s, net %s" % (
            row["symbol"], args.side, args.qty, args.entry, args.exit, inr(g), inr(ch), inr(net)))
        n, pnl = today_summary(core.parse_date(row["date"]))
        print("Today: %d trades, net %s (daily loss limit %s)" % (n, inr(pnl), inr(cfg["daily_loss_limit"], 0)))
        return
    if args.action == "today":
        n, pnl = today_summary()
        print("Today: %d of %d trades used, net %s, loss limit left %s" % (
            n, cfg["max_trades_per_day"], inr(pnl), inr(cfg["daily_loss_limit"] + min(0, pnl))))
        return
    rows = load()
    since = (core.today_ist() - datetime.timedelta(days=args.days)).isoformat()
    rows = [r for r in rows if r["date"] >= since]
    print(core.hr("Journal, last %d days" % args.days))
    if not rows:
        print("No trades logged. Use: python -m nse journal add --symbol X --qty N --entry P --exit P")
        return
    wins = [r for r in rows if r["net"] > 0]
    losses = [r for r in rows if r["net"] <= 0]
    lo, hi = ind.wilson(len(wins), len(rows))
    gp, gl = sum(r["net"] for r in wins), -sum(r["net"] for r in losses)
    eq = peak = dd = 0.0
    for r in sorted(rows, key=lambda r: r["date"]):
        eq += r["net"]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    print("Trades %d | win rate %.0f%% (95%% range %.0f-%.0f%%) | net %s | charges paid %s" % (
        len(rows), 100.0 * len(wins) / len(rows), lo * 100, hi * 100, inr(sum(r["net"] for r in rows)),
        inr(sum(r["charges"] for r in rows))))
    print("Avg win %s | avg loss %s | profit factor %s | max drawdown %s" % (
        inr(ind.mean([r["net"] for r in wins])), inr(ind.mean([r["net"] for r in losses])),
        "%.2f" % (gp / gl) if gl else "-", inr(-dd)))
    by = {}
    for r in rows:
        by.setdefault(r["setup"] or "-", []).append(r["net"])
    for k, v in sorted(by.items()):
        print("  %-12s %3d trades  net %s  win %.0f%%" % (k, len(v), inr(sum(v)),
                                                         100.0 * sum(1 for x in v if x > 0) / len(v)))
