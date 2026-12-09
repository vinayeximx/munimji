"""python -m nse <command> ...   (run from C:\\Market)"""

import argparse
import importlib
import sys

from . import core

HELP = """NSE Trader commands (run from C:\\Market):
  status                          market open/closed, holidays, your limits
  analyze SYMBOL                  full analysis of one stock
  scan daily --index nifty200     swing / next-day setups from daily charts
  scan orb --index nifty100       live opening-range breakouts
  news SYMBOL [SYMBOL...]         NSE filings, results dates, headlines
  entry check SYMBOL --setup orb  waiting / triggered / expired
  entry watch SYMBOL              re-check every 30s until it triggers
  plan SYMBOL --stop mid --target 2R --write     stop, target, flat time
  backtest                        replay the plan: past sessions + 10,000 sims
  size --write                    quantity from your risk, with all charges
  risk                            PASS / BLOCK against your limits
  ticket                          what to type into your broker app
  alerts add|list|check|watch     price and time alerts
  journal add|stats|today         log trades, real win rate after charges
  verify SYMBOL... [--date D]     Yahoo vs NSE official bhavcopy
  radar [--amount 10000]          live Top 5 with day-wise rupee estimates
  web                             open the browser app (http://localhost:8005)
"""


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m nse", description=HELP,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("status")

    a = sub.add_parser("analyze")
    a.add_argument("symbol")
    a.add_argument("--fwd", type=int, default=10, help="sessions ahead for the history check")
    a.add_argument("--no-fundamentals", action="store_true")
    a.add_argument("--amount", type=float, default=10000, help="rupees to estimate profit/loss for")

    rd = sub.add_parser("radar")
    rd.add_argument("--amount", type=float, default=10000)
    rd.add_argument("--index", default="nifty500")

    w = sub.add_parser("web")
    w.add_argument("--port", type=int, default=8005)
    w.add_argument("--host", default="127.0.0.1", help="0.0.0.0 on a cloud server (needs WEB_PASSWORD)")
    w.add_argument("--no-browser", action="store_true")

    s = sub.add_parser("scan")
    s.add_argument("mode", choices=["daily", "orb", "pdhl"])
    s.add_argument("--index", default=None, help="nifty50, nifty100, nifty200, nifty500, fno, ...")
    s.add_argument("--symbols", default=None, help="comma list instead of an index")
    s.add_argument("--side", choices=["long", "short", "both"], default=None)
    s.add_argument("--top", type=int, default=15)
    s.add_argument("--min-rvol", type=float, default=1.0)
    s.add_argument("--write", action="store_true", help="save to trader/scan.json")

    n = sub.add_parser("news")
    n.add_argument("symbols", nargs="+")
    n.add_argument("--hours", type=int, default=24)

    e = sub.add_parser("entry")
    e.add_argument("action", choices=["check", "watch"])
    e.add_argument("symbol")
    e.add_argument("--setup", choices=["orb", "pdhl"], default="orb")
    e.add_argument("--side", choices=["long", "short"], default="long")
    e.add_argument("--min-rvol", type=float, default=1.0)
    e.add_argument("--no-vwap", action="store_true")
    e.add_argument("--every", type=int, default=30)

    pl = sub.add_parser("plan")
    pl.add_argument("symbol", nargs="?")
    pl.add_argument("--setup", choices=["orb", "pdhl"], default=None)
    pl.add_argument("--side", choices=["long", "short"], default=None)
    pl.add_argument("--entry", type=float, default=None, help="entry price (default: trigger close)")
    pl.add_argument("--stop", default=None, help="mid, range, bar, atr:1.5, pct:1, or a price")
    pl.add_argument("--target", default="2R", help="2R, pct:2, or a price")
    pl.add_argument("--flat-by", default=None)
    pl.add_argument("--write", action="store_true")

    b = sub.add_parser("backtest")
    b.add_argument("--sims", type=int, default=10000)
    b.add_argument("--seed", type=int, default=7)
    b.add_argument("--days", type=int, default=59)
    b.add_argument("--no-vol-scale", action="store_true")
    b.add_argument("--write", action="store_true")

    z = sub.add_parser("size")
    z.add_argument("--capital", type=float, default=None)
    z.add_argument("--risk", type=float, default=None, help="max loss in rupees, charges included")
    z.add_argument("--write", action="store_true")

    sub.add_parser("risk")
    sub.add_parser("ticket")

    al = sub.add_parser("alerts")
    al.add_argument("action", choices=["add", "list", "check", "watch", "clear"])
    al.add_argument("symbol", nargs="?")
    al.add_argument("--above", type=float)
    al.add_argument("--below", type=float)
    al.add_argument("--at", help="HH:MM time alert")
    al.add_argument("--note", default="")
    al.add_argument("--from-plan", action="store_true")
    al.add_argument("--every", type=int, default=30)

    j = sub.add_parser("journal")
    j.add_argument("action", choices=["add", "stats", "today"])
    j.add_argument("--symbol")
    j.add_argument("--side", choices=["long", "short"], default="long")
    j.add_argument("--qty", type=int)
    j.add_argument("--entry", type=float)
    j.add_argument("--exit", type=float)
    j.add_argument("--product", choices=["MIS", "CNC"], default="MIS")
    j.add_argument("--setup", default="")
    j.add_argument("--note", default="")
    j.add_argument("--date", default=None)
    j.add_argument("--days", type=int, default=90)

    v = sub.add_parser("verify")
    v.add_argument("symbols", nargs="*")
    v.add_argument("--index", default=None)
    v.add_argument("--date", default=None)

    args = p.parse_args(argv)
    if not args.cmd:
        print(HELP)
        return 0
    mod = {"status": "status", "analyze": "analyze", "scan": "scan", "news": "news",
           "entry": "entry", "plan": "plan", "backtest": "backtest", "size": "size",
           "risk": "risk", "ticket": "ticket", "alerts": "alerts", "journal": "journal",
           "verify": "verify", "web": "web", "radar": "radar_cli"}[args.cmd]
    try:
        core.ensure_dirs()
        importlib.import_module("nse." + mod).run(args)
    except core.NSEError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nstopped.")
        return 130
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main())
