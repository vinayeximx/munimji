"""Position sizing: how many shares so that a stop-out, charges included, costs
no more than your max loss per trade. Writes trader/orders.json."""

import hashlib
import json

from . import charges, core
from .core import inr, num, NSEError


def qty_for(side, entry, stop, cfg, risk_budget=None, capital=None):
    """Largest quantity whose net loss at the stop (charges + slippage included)
    fits the risk budget and whose value fits the capital limits."""
    risk_budget = cfg["risk_per_trade"] if risk_budget is None else risk_budget
    capital = cfg["capital"] if capital is None else capital
    rates = cfg["charges"]
    slip = cfg.get("slippage_pct", 0) / 100
    rps = abs(entry - stop)
    if rps <= 0:
        raise NSEError("stop must differ from entry")
    max_value = capital * cfg["leverage"] * cfg["max_position_pct"] / 100
    q = min(int(risk_budget // rps), int(max_value // entry))
    sgn = 1 if side == "long" else -1
    while q > 0:
        e_fill = entry * (1 + sgn * slip)
        s_fill = stop * (1 - sgn * slip)
        _, _, net = charges.trade_pnl(side, q, e_fill, s_fill, "MIS", rates)
        if -net <= risk_budget:
            break
        q -= max(1, q // 50)
    return max(q, 0), max_value


def order_hash(o):
    keys = ("symbol", "side", "qty", "entry", "stop", "target", "flat_by", "day")
    return hashlib.sha1(json.dumps([o.get(k) for k in keys]).encode()).hexdigest()[:12]


def describe(side, qty, entry, stop, target, cfg):
    rates = cfg["charges"]
    slip = cfg.get("slippage_pct", 0) / 100
    sgn = 1 if side == "long" else -1
    e_fill = entry * (1 + sgn * slip)
    g_s, c_s, n_s = charges.trade_pnl(side, qty, e_fill, stop * (1 - sgn * slip), "MIS", rates)
    g_t, c_t, n_t = charges.trade_pnl(side, qty, e_fill, target, "MIS", rates)
    return {"loss_at_stop_gross": g_s, "charges_at_stop": c_s, "loss_at_stop_net": n_s,
            "profit_at_target_gross": g_t, "charges_at_target": c_t, "profit_at_target_net": n_t,
            "rr_net": (n_t / -n_s) if n_s < 0 else None,
            "breakeven": charges.breakeven_move(side, qty, entry, "MIS", rates)}


def run(args):
    cfg = core.load_config()
    plan = core.read_json(core.trader_path("plan.json"))
    if not plan:
        raise NSEError("no trader/plan.json. Run `python -m nse plan SYMBOL --write` first")
    side, entry, stop, target = plan["side"], plan["entry"], plan["stop"], plan["target"]
    risk_budget = args.risk if args.risk is not None else cfg["risk_per_trade"]
    capital = args.capital if args.capital is not None else cfg["capital"]
    qty, max_value = qty_for(side, entry, stop, cfg, risk_budget, capital)
    if qty < 1:
        raise NSEError("even 1 share would lose more than %s at this stop (%s/share). "
                       "Use a tighter stop, a bigger max loss, or skip." % (inr(risk_budget), num(abs(entry - stop))))
    d = describe(side, qty, entry, stop, target, cfg)
    value = qty * entry
    margin = value / cfg["leverage"]
    capped = int(risk_budget // abs(entry - stop)) > int(max_value // entry)
    print(core.hr("Size: %s %s %s" % (plan["symbol"], side, plan["setup"].upper())))
    print("Capital %s | max loss %s (charges and %.2f%% slippage included)" % (
        inr(capital, 0), inr(risk_budget, 0), cfg.get("slippage_pct", 0)))
    print("Quantity  %d shares x %s = %s  (margin used %s at %gx)" % (
        qty, num(entry), inr(value), inr(margin), cfg["leverage"]))
    if capped:
        print("          capped by capital: max position %s" % inr(max_value, 0))
    print("At stop   %s: %s gross, %s charges => %s net" % (
        num(stop), inr(d["loss_at_stop_gross"]), inr(d["charges_at_stop"]), inr(d["loss_at_stop_net"])))
    print("At target %s: %s gross, %s charges => %s net" % (
        num(target), inr(d["profit_at_target_gross"]), inr(d["charges_at_target"]), inr(d["profit_at_target_net"])))
    print("Net reward:risk %.2f | breakeven price %s (covers charges)" % (d["rr_net"] or 0, num(d["breakeven"])))
    order = {"symbol": plan["symbol"], "side": side, "product": "MIS", "qty": qty, "entry": entry,
             "stop": stop, "target": target, "flat_by": plan["flat_by"], "day": plan["day"],
             "setup": plan["setup"], "value": value, "margin": margin, "risk_budget": risk_budget,
             "capital": capital}
    order.update(d)
    order["id"] = order_hash(order)
    if args.write:
        core.write_json(core.trader_path("orders.json"), {"orders": [order], "risk": None})
        print("Saved trader/orders.json.  Next: python -m nse risk")
    else:
        print("(add --write to save the order)")
