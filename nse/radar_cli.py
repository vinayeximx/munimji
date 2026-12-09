"""`python -m nse radar`: the web app's live Top 5, printed once in the terminal."""

from . import core, radar
from .core import inr, num, pct


def run(args):
    cfg = core.load_config()
    r = radar.Radar(args.index)
    print("Ranking %s (first run reads 5 years per stock, about 30 seconds)..." % args.index)
    r.run_once()
    v = r.view(args.amount, cfg)
    print(core.hr("Top 5 for %s, %s (%s)" % (inr(args.amount, 0), v["updated"], v["note"])))
    if v.get("regime", {}).get("down"):
        print("! Nifty trend is DOWN: long trades win less often. Smaller size, or stay in cash.")
    for i, p in enumerate(v["picks"], 1):
        m, t = p["money"], p["trade"]
        print()
        print("%d. %s  %s  %s  score %.0f/100" % (i, p["symbol"], num(p["price"]), pct(p["chg_pct"], 1), p["score"]))
        if p.get("results"):
            print("   ! Results %s: a position before results is a gamble" % p["results"])
        if p.get("stale"):
            print("   ! No live quote: the rupees below use the last close")
        print("   %d shares: stop %s -> %s | target %s -> %s | past %d: target first %.0f%%, stop first %.0f%%, avg %s" % (
            m["qty"], num(m["stop"]), inr(m["loss"], 0), num(m["target"]), inr(m["profit"], 0),
            t["n"] if t else 0, t["target_pct"] if t else 0, t["stop_pct"] if t else 0, inr(m.get("expected"), 0)))
        print("   Day-wise (median): " + "  ".join("D%d %s" % (d["day"], inr(d["med"], 0)) for d in m["daywise"]))
        for w in sorted(p["why"], key=lambda w: -abs(w[0]))[:3]:
            if w[0]:
                print("   %+3.0f %s" % w)
    if v["picks"] and v["picks"][0]["score"] < 60:
        print("\nNo strong pick today (top score under 60). Not trading is also a decision.")
    print("\nRanked on evidence, not a forecast. Always use the stop. Not investment advice.")
