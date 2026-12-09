"""Load one stock's intraday session as of `now` (live, or a replayed moment)."""

import collections

from . import core, data

Session = collections.namedtuple(
    "Session", "symbol day bars history day_open prev_day daily live meta")


def load(sym, now=None, rng="1mo"):
    now = now or core.now_ist()
    sym = data.clean_symbol(sym)
    meta, sessions = data.intraday(sym, rng)
    _, dbars = data.daily(sym, "6mo")
    dmap = collections.OrderedDict((b.t.date(), b) for b in dbars)
    days = [d for d in sessions if d <= now.date()]
    if not days:
        raise core.NSEError("no intraday bars for %s on or before %s" % (sym, now.date()))
    day = days[-1]
    bars = sessions[day]
    live = False
    if day == now.date():
        bars = data.complete_bars(bars, now)
        live = core.market_phase(now)[0] == "open"
    history = [sessions[d] for d in days[:-1]]
    prev = [b for d, b in dmap.items() if d < day]
    return Session(sym, day, bars, history, dmap[day].o if day in dmap else None,
                   prev[-1] if prev else None, list(dmap.values()), live, meta)
