"""Cross-check Yahoo's numbers against NSE's official bhavcopy for one day."""

from . import core, data
from .core import num, NSEError


def _close_enough(a, b, rel=0.0005, absol=0.05):
    if a is None or b is None:
        return False
    return abs(a - b) <= max(absol, abs(b) * rel)


def run(args):
    if args.symbols:
        syms = [data.clean_symbol(s) for s in args.symbols]
    else:
        syms = [m["symbol"] for m in data.index_members(args.index or "nifty50")]
    day = core.parse_date(args.date) if args.date else None
    bday, bh = data.latest_bhav(day or core.today_ist())
    if not bh:
        raise NSEError("no NSE bhavcopy found on or before %s" % (day or core.today_ist()))
    if day and bday != day:
        print("NSE has no bhavcopy for %s; using %s" % (day, bday))

    def first(sym):
        return {b.t.date(): b for b in data.daily(sym, "1mo", patch=False)[1]}   # raw Yahoo, to test Yahoo itself
    raw, errs = data.many(first, syms)
    if not day and raw and not any(bday in v for v in raw.values()):
        lag = bday
        bday = core.prev_trading_day(bday)
        bh = data.bhav_full(bday)
        print("Yahoo's daily series has not caught up to %s yet (the tools fill that day from NSE's file)." % lag)
        print("Checking Yahoo on %s instead." % bday)
    print(core.hr("Yahoo vs NSE bhavcopy, %s, %d stocks" % (bday.isoformat(), len(syms))))

    def one(sym):
        d = raw.get(sym, {}).get(bday)
        intr = None
        try:
            _, ses = data.intraday(sym, "5d")
            ib = ses.get(bday)
            if ib:
                intr = (max(b.h for b in ib), min(b.l for b in ib))
        except NSEError:
            pass
        return d, intr

    got, errs2 = data.many(one, [s for s in syms if s in raw])
    errs.update(errs2)
    ok_close = ok_ohlc = ok_vol = n = 0
    bad = []
    intr_gap = 0
    for sym in syms:
        if sym not in got or sym not in bh:
            continue
        y, intr = got[sym]
        off = bh[sym]
        if y is None:
            bad.append("%s: Yahoo has no bar for %s" % (sym, bday))
            continue
        n += 1
        c_ok = _close_enough(y.c, off["close"])
        o_ok = all(_close_enough(a, b) for a, b in ((y.o, off["open"]), (y.h, off["high"]), (y.l, off["low"])))
        v_ok = off["volume"] and abs(y.v - off["volume"]) / off["volume"] <= 0.01
        ok_close += c_ok
        ok_ohlc += c_ok and o_ok
        ok_vol += bool(v_ok)
        if not (c_ok and o_ok):
            bad.append("%s: Yahoo O/H/L/C %s/%s/%s/%s vs NSE %s/%s/%s/%s" % (
                sym, num(y.o), num(y.h), num(y.l), num(y.c), num(off["open"]), num(off["high"]),
                num(off["low"]), num(off["close"])))
        if intr and not (_close_enough(intr[0], off["high"]) and _close_enough(intr[1], off["low"])):
            intr_gap += 1
    if not n:
        raise NSEError("nothing to compare")
    print("Daily close matches NSE:     %d / %d  (%.0f%%)" % (ok_close, n, 100.0 * ok_close / n))
    print("Full O/H/L/C matches NSE:    %d / %d  (%.0f%%)" % (ok_ohlc, n, 100.0 * ok_ohlc / n))
    print("Volume within 1%% of NSE:     %d / %d  (%.0f%%)" % (ok_vol, n, 100.0 * ok_vol / n))
    print("5-min bars miss the day's official high or low on %d of %d stocks" % (intr_gap, n))
    print("  (Yahoo's 09:15 bar skips the opening-auction print; the tools add the official open")
    print("   to the opening range for this reason.)")
    for b in bad[:15]:
        print("  x " + b)
    if errs:
        print("%d symbols failed to load: %s" % (len(errs), ", ".join(sorted(errs)[:10])))
