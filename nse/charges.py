"""Indian equity trading charges (default: Zerodha's published rates).

Every rate lives in trader/config.json under "charges", so a change in STT,
exchange fees or your broker's brokerage is a config edit, not a code edit.
Contract notes round STT and stamp duty to the rupee; this keeps paise, so
expect a difference of a rupee or two at most.
"""


def for_bse(rates, group):
    """The rates for a share that trades only on BSE: BSE's own transaction charge for its
    scrip group (X, XT, Z, ZP are Rs 10,000 per crore), instead of NSE's."""
    pct = (rates.get("bse_group_txn_pct") or {}).get((group or "").upper(), rates.get("bse_txn_pct", 0.00375))
    return dict(rates, exchange_txn_pct=pct)


def round_trip(buy_value, sell_value, product, rates):
    """Charges for one buy order and one sell order. product: 'MIS' (intraday) or 'CNC'."""
    r = rates
    turnover = buy_value + sell_value
    if product == "MIS":
        def brk(v):
            return min(r["brokerage_cap"], v * r["brokerage_pct"] / 100) if v > 0 else 0.0
        brokerage = brk(buy_value) + brk(sell_value)
        stt = sell_value * r["stt_intraday_sell_pct"] / 100
        stamp = buy_value * r["stamp_intraday_buy_pct"] / 100
        dp = 0.0
    else:
        brokerage = 2 * r["delivery_brokerage"] if r["delivery_brokerage"] else 0.0
        stt = turnover * r["stt_delivery_pct"] / 100
        stamp = buy_value * r["stamp_delivery_buy_pct"] / 100
        dp = r["dp_charge_per_sell"] if sell_value > 0 else 0.0
    txn = turnover * r["exchange_txn_pct"] / 100
    sebi = turnover * r["sebi_per_crore"] / 1e7
    gst = (brokerage + txn + sebi) * r["gst_pct"] / 100
    total = brokerage + stt + txn + sebi + stamp + gst + dp
    return {"brokerage": brokerage, "stt": stt, "exchange": txn, "sebi": sebi, "stamp": stamp,
            "gst": gst, "dp": dp, "total": total}


def trade_pnl(side, qty, entry, exit_, product, rates):
    """(gross, charges, net) for a closed trade. side 'long' or 'short'."""
    if side == "long":
        buy, sell = qty * entry, qty * exit_
    else:
        sell, buy = qty * entry, qty * exit_
    gross = sell - buy
    ch = round_trip(buy, sell, product, rates)["total"]
    return gross, ch, gross - ch


def breakeven_move(side, qty, entry, product, rates):
    """Price the stock must reach before the trade covers its own charges."""
    if qty <= 0:
        return None
    lo, hi = 0.0, entry * 0.05
    for _ in range(60):
        mid = (lo + hi) / 2
        px = entry + mid if side == "long" else entry - mid
        if trade_pnl(side, qty, entry, px, product, rates)[2] >= 0:
            hi = mid
        else:
            lo = mid
    return entry + hi if side == "long" else entry - hi
