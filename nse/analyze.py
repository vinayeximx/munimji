"""One-stock analysis for the terminal. The numbers come from research.compute,
the same engine the web app uses, so both always agree."""

from . import core, research
from .core import inr, pct, num


def run(args):
    r = research.compute(args.symbol, amount=args.amount, fwd=args.fwd)
    r.pop("_prof", None)
    p, n, t = r["price"], r["numbers"], r["trend"]
    print(core.hr("%s  %s (%s)" % (r["symbol"], r["name"], r["exchange"])))
    print("Price      %s  %s today%s" % (inr(p["last"]), pct(p["change_pct"]), "  (live)" if p["live"] else ""))
    print("Market     %s" % r["market"]["note"])
    v = r["verify"]
    if v.get("match") is not None:
        print("Verified   %s close %s vs %s %s  %s" % (v["day"], num(v["ours"]), v["source"], num(v["official"]),
                                                      "MATCH" if v["match"] else "MISMATCH: trust the exchange"))
    for w in r["warnings"]:
        print("! " + w)

    g = r["guide"]
    print()
    print(core.hr("Guide: %s" % g["verdict"]))
    print(g["headline"])
    for x in g["points"]:
        print("  . " + x)

    print()
    print(core.hr("Trend and momentum (score %+d, %s)" % (t["score"], t["bias"])))
    for x in t["reasons"]:
        print("  %s %s" % ({1: "+", -1: "-", 0: "!"}[x["s"]], x["t"]))
    if t["adx"] is not None:
        print("  . ADX %.0f: %s" % (t["adx"], "strong trend" if t["adx"] >= 25 else
                                    "weak / sideways" if t["adx"] < 20 else "trend forming"))

    print()
    print(core.hr("Numbers"))
    print("  EMA 20 / 50 / 200   %s / %s / %s" % (num(n["ema20"]), num(n["ema50"]), num(n["ema200"])))
    print("  RSI 14 %s | ATR %s (%s of price) | 52w %s - %s" % (
        num(n["rsi"], 1), num(n["atr"]), "%.2f%%" % n["atr_pct"] if n["atr_pct"] else "-",
        num(n["lo52"]), num(n["hi52"])))
    print("  Returns  " + "  ".join("%s %s" % (k, pct(x, 1)) for k, x in n["returns"].items() if x is not None))
    if n["rs_nifty"]:
        print("  vs Nifty " + "  ".join("%s %s" % (k, pct(x, 1)) for k, x in n["rs_nifty"].items()))
    if r["delivery"]:
        print("  Delivery " + "  ".join("%s %.0f%%" % (d["day"][5:], d["pct"]) for d in r["delivery"]))

    lv = r["levels"]
    print()
    print(core.hr("Levels"))
    pv = lv["pivots"]
    print("  Pivots: S2 %s  S1 %s  P %s  R1 %s  R2 %s" % tuple(num(pv[k]) for k in ("S2", "S1", "P", "R1", "R2")))
    print("  Support    " + ("  ".join("%s (%dx)" % (num(x["p"]), x["n"]) for x in lv["support"]) or "none nearby"))
    print("  Resistance " + ("  ".join("%s (%dx)" % (num(x["p"]), x["n"]) for x in lv["resistance"]) or "none"))

    f = r["facts"]
    print()
    print(core.hr("Exchange facts and events"))
    print("  Series %s | band %s | F&O %s%s" % (
        f["series"] or "-", "none (F&O, dynamic)" if f["band"] is None else "%g%%" % f["band"],
        "yes" if f["fno"] else "no", " | TRADE-TO-TRADE: no intraday" if f["t2t"] else ""))
    if r["events"] is None:
        print("  results calendar unavailable right now")
    elif r["events"]:
        for e in r["events"]:
            print("  ! %s  %s  %s" % (e["date"], e["purpose"], e["desc"][:80]))
    else:
        print("  no board meeting / results in the next 30 days")

    if r["fundamentals"] and not args.no_fundamentals:
        print()
        print(core.hr("Quarterly results (Yahoo, Rs crore)"))
        for q in r["fundamentals"]:
            print("  %s  revenue %9s  profit %9s  EPS %6s  profit YoY %s" % (
                q["q"], num(q["revenue_cr"], 0), num(q["profit_cr"], 0), num(q["eps"]), pct(q["profit_yoy"], 0)))

    h = r["history"]
    print()
    print(core.hr("What happened next, historically (5 years)"))
    if h["same"] and h["same"]["n"] >= 15:
        s = h["same"]
        print("  %d days looked like today. %d sessions later: UP %.0f%% of the time (range %.0f-%.0f%%), "
              "median %s" % (s["n"], h["fwd"], s["up_pct"], s["ci"][0], s["ci"][1], pct(s["median"], 1)))
    else:
        print("  Too few days looked like today to judge.")
    if h["base"]:
        print("  Any day: UP %.0f%%, median %s (n=%d)" % (h["base"]["up_pct"], pct(h["base"]["median"], 1),
                                                          h["base"]["n"]))

    e, m = r["estimate"], r.get("pnl")
    print()
    print(core.hr("If you put %s" % inr(e["amount"], 0)))
    if e.get("error"):
        print("  " + e["error"])
    else:
        if m:   # the same plan the web card shows
            print("  %d shares = %s. Stop %s -> %s | target %s -> %s (charges and slippage included, "
                  "max %d sessions)" % (m["qty"], inr(m["invested"]), num(m["stop"]), inr(m["loss"]),
                                        num(m["target"]), inr(m["profit"]), m["hold"]))
            st = m.get("trade")
            if st:
                print("  Past %d %s: target first %.0f%%, stop first %.0f%%, time-out %.0f%%; average about %s "
                      "per trade" % (st["n"], "cases like today" if m.get("basis") == "same" else "cases (any day)",
                                     st["target_pct"], st["stop_pct"], st["time_pct"], inr(m.get("expected"), 0)))
            if m.get("worst") is not None:
                print("  Worst past case at this size: %s (a gap can jump past the stop)" % inr(m["worst"], 0))
        for s in e.get("scenarios", []):
            print("  %-28s %s -> %s" % (s["label"], pct(s["ret_pct"], 1), inr(s["pnl"], 0)))
    core.write_json(core.trader_path("analysis-%s.json" % r["symbol"]), r)
    print()
    print("Saved trader/analysis-%s.json. Past odds, not a promise. Not investment advice." % r["symbol"])
