"""Risk manager: PASS or BLOCK every order in trader/orders.json, with reasons."""

import datetime

from . import core, data, ind, journal, size
from .core import inr, num, NSEError

PASS, WARN, BLOCK = "PASS", "WARN", "BLOCK"


def check_order(o, cfg, plan, now):
    out = []

    def add(status, name, detail):
        out.append({"status": status, "check": name, "detail": detail})

    side, qty, entry, stop, target = o["side"], o["qty"], o["entry"], o["stop"], o["target"]
    sgn = 1 if side == "long" else -1
    sym = o["symbol"]

    # shape of the order
    if qty < 1:
        add(BLOCK, "quantity", "quantity is %d" % qty)
    if not (sgn * (target - entry) > 0 and sgn * (entry - stop) > 0):
        add(BLOCK, "levels", "stop / entry / target are not in order for a %s" % side)
    else:
        add(PASS, "levels", "stop %s < entry %s < target %s" % (num(min(stop, target)), num(entry),
                                                                 num(max(stop, target))) if side == "long"
            else "target %s < entry %s < stop %s" % (num(target), num(entry), num(stop)))
    if side == "short" and not cfg["allow_short"]:
        add(BLOCK, "shorting", "shorts are off (allow_short in trader/config.json)")

    # money limits
    loss = -o["loss_at_stop_net"]
    add(PASS if loss <= cfg["risk_per_trade"] + 0.5 else BLOCK, "max loss per trade",
        "%s at the stop incl. charges, limit %s" % (inr(loss), inr(cfg["risk_per_trade"], 0)))
    n_today, pnl_today = journal.today_summary(now.date())
    left = cfg["daily_loss_limit"] + min(0.0, pnl_today)
    add(PASS if loss <= left else BLOCK, "daily loss limit",
        "today so far %s (closed trades in the journal; open positions are not counted, add their risk "
        "yourself); this trade can lose %s; room left %s" % (inr(pnl_today), inr(loss), inr(left)))
    add(PASS if n_today < cfg["max_trades_per_day"] else BLOCK, "trades per day",
        "%d of %d used today" % (n_today, cfg["max_trades_per_day"]))
    rr = o.get("rr_net") or 0
    add(PASS if rr >= cfg["min_reward_risk"] else BLOCK, "reward:risk",
        "%.2f after charges, minimum %.1f" % (rr, cfg["min_reward_risk"]))
    cap = o.get("capital", cfg["capital"])      # size --capital can override the configured capital
    if o["margin"] > cap:
        add(BLOCK, "capital", "margin %s is more than capital %s" % (inr(o["margin"]), inr(cap)))
    else:
        add(PASS, "capital", "uses %s of %s" % (inr(o["margin"], 0), inr(cap, 0)))
    ch_share = o["charges_at_stop"] / loss * 100 if loss else 0
    add(WARN if ch_share > 25 else PASS, "charges",
        "charges are %.0f%% of the money at risk%s" % (ch_share, ": the stop is too tight for the costs"
                                                       if ch_share > 25 else ""))
    dist = abs(entry - stop) / entry * 100
    add(WARN if dist < 0.15 or dist > 4 else PASS, "stop distance", "%.2f%% from entry" % dist)

    # time
    w0, w1 = (core.parse_hhmm(x) for x in cfg["entry_window"])
    flat = core.parse_hhmm(o["flat_by"])
    phase, _ = core.market_phase(now)
    if o["day"] != now.date().isoformat():
        add(BLOCK if phase == "open" else WARN, "plan date",
            "the plan is from %s; today is %s. Re-plan from today's bars." % (o["day"], now.date()))
    elif phase != "open":
        add(WARN, "market", "market is not open now; run risk again right before entering")
    else:
        t = now.time()
        add(PASS if w0 <= t <= w1 else BLOCK, "entry window",
            "now %s, window %s-%s" % (t.strftime("%H:%M"), cfg["entry_window"][0], cfg["entry_window"][1]))
        mins = (datetime.datetime.combine(now.date(), flat) -
                datetime.datetime.combine(now.date(), t)).total_seconds() / 60
        add(PASS if mins >= 30 else BLOCK, "time to flat", "%.0f minutes until %s" % (mins, o["flat_by"]))

    # exchange rules
    try:
        bands = data.sec_bands()
        info = bands.get(sym)
        if info is None:
            add(WARN, "series", "%s not in NSE's price-band list; check it trades in EQ" % sym)
        elif info["series"] in ("BE", "BZ"):
            add(BLOCK, "series", "%s is in %s (trade-to-trade): intraday is not allowed" % (sym, info["series"]))
        else:
            add(PASS, "series", "%s, EQ series" % sym)
        if info:
            _, dbars = data.daily(sym, "1mo")
            prev = [b for b in dbars if b.t.date() < core.parse_date(o["day"])]
            pc = prev[-1].c if prev else None
            if pc and info["band"]:
                up, dn = pc * (1 + info["band"] / 100), pc * (1 - info["band"] / 100)
                near = (up - entry) / entry * 100 if side == "long" else (entry - dn) / entry * 100
                beyond = (target > up) if side == "long" else (target < dn)
                st = BLOCK if near < 1 else WARN if beyond else PASS
                add(st, "circuit limit", "%g%% band: %s - %s; entry is %.1f%% from the %s circuit%s" % (
                    info["band"], num(dn), num(up), near, "upper" if side == "long" else "lower",
                    "; target is beyond it" if beyond else ""))
            elif pc:
                add(PASS, "circuit limit", "no fixed band (F&O stock); NSE applies dynamic limits")
            vol20 = ind.mean([b.v * b.c for b in prev[-20:]]) / 1e7 if prev else 0
            add(PASS if vol20 >= cfg["min_turnover_cr"] else WARN, "liquidity",
                "average daily turnover Rs %.0f crore (minimum %g)" % (vol20, cfg["min_turnover_cr"]))
    except Exception as e:
        add(WARN, "exchange data", "could not load NSE price bands (%s)" % e)
    ev = data.events_for(sym, 7)
    if ev is None:
        add(WARN, "results", "could not load NSE's results calendar; check it yourself")
    else:
        lim = core.parse_date(o["day"]) + datetime.timedelta(days=cfg.get("block_results_days", 1))
        hits = [e for e in ev if core.parse_date(o["day"]) <= e["date"] <= lim]
        if hits:
            add(BLOCK, "results", "%s on %s: prices can gap hard" % (hits[0]["purpose"],
                                                                    hits[0]["date"].strftime("%d %b")))
        else:
            add(PASS, "results", "no board meeting / results within %d day(s)" % cfg.get("block_results_days", 1))

    # evidence
    bt = (plan or {}).get("backtest") if plan and plan.get("symbol") == sym else None
    if not bt:
        add(WARN, "backtest", "not backtested. Run: python -m nse backtest --write")
    else:
        v = bt.get("verdict")
        if v == "NO EDGE" and cfg.get("block_no_edge", True):
            add(BLOCK, "backtest", "verdict NO EDGE: this rule lost money here recently "
                                   "(set block_no_edge false in config to allow)")
        else:
            add(PASS if v == "EDGE" else WARN, "backtest", "verdict %s" % v)
    return out


def run(args):
    cfg = core.load_config()
    book = core.read_json(core.trader_path("orders.json"))
    if not book or not book.get("orders"):
        raise NSEError("no trader/orders.json. Run `python -m nse size --write` first")
    plan = core.read_json(core.trader_path("plan.json"))
    now = core.now_ist()
    results = []
    for o in book["orders"]:
        if size.order_hash(o) != o.get("id"):
            raise NSEError("order %s was edited after sizing. Run size --write again." % o.get("symbol"))
        checks = check_order(o, cfg, plan, now)
        status = BLOCK if any(c["status"] == BLOCK for c in checks) else PASS
        print(core.hr("Risk check: %s %s %d @ %s" % (o["symbol"], o["side"], o["qty"], num(o["entry"]))))
        for c in checks:
            print("  %-5s %-19s %s" % (c["status"], c["check"], c["detail"]))
        warns = sum(1 for c in checks if c["status"] == WARN)
        print("=> %s%s" % (status, " (%d warnings: read them)" % warns if warns and status == PASS else ""))
        results.append({"id": o["id"], "status": status, "checks": checks, "at": now.isoformat()})
    book["risk"] = results
    core.write_json(core.trader_path("orders.json"), book)
    print("\nSaved to trader/orders.json.  Next: python -m nse ticket")
