"""Intraday setups shared by the scanner, the entry timer and the backtester,
so all three apply exactly the same rule.

  orb   Opening-range breakout. Range = 09:15-09:30 (first three 5-minute bars,
        widened to include the day's official open, because Yahoo's 09:15 bar
        misses the opening-auction print). Long trigger: the first completed
        5-minute bar from 09:30 that closes above the range high and above
        VWAP. Short: closes below the low and below VWAP.
  pdhl  Previous-day high/low breakout. Long trigger: first bar from 09:20
        that closes above yesterday's high (and above VWAP); short mirrors it.
"""

import datetime

from . import core, ind
from .core import NSEError

SETUPS = ("orb", "pdhl")
DEFAULT_STOP = {"orb": "mid", "pdhl": "bar"}


def _at(day, t):
    return datetime.datetime.combine(day, t, core.IST)


def opening_range(bars, day_open=None, minutes=15):
    if not bars:
        return None
    day = bars[0].t.date()
    end = _at(day, core.OPEN) + datetime.timedelta(minutes=minutes)
    rb = [b for b in bars if b.t < end]
    if not rb:
        return None
    hi, lo = max(b.h for b in rb), min(b.l for b in rb)
    if day_open:
        hi, lo = max(hi, day_open), min(lo, day_open)
    return {"hi": hi, "lo": lo, "mid": (hi + lo) / 2, "start": end, "bars": len(rb)}


def levels(setup, bars, day_open=None, prev_day=None, or_minutes=15):
    """{hi, lo, mid, start}: the range a breakout must clear and when watching starts."""
    if setup == "orb":
        return opening_range(bars, day_open, or_minutes)
    if setup == "pdhl":
        if prev_day is None or not bars:
            return None
        day = bars[0].t.date()
        return {"hi": prev_day.h, "lo": prev_day.l, "mid": (prev_day.h + prev_day.l) / 2,
                "start": _at(day, datetime.time(9, 20)), "bars": 0}
    raise NSEError("unknown setup %r (use %s)" % (setup, ", ".join(SETUPS)))


def find_trigger(bars, lv, side, last_entry, use_vwap=True, history=None, min_rvol=None):
    """First completed bar that confirms the breakout, or None. With min_rvol,
    a breakout bar on thin volume is skipped and the next one is tried.
    bars must already be limited to completed bars."""
    vw = ind.vwap(bars)
    for i, b in enumerate(bars):
        if b.t < lv["start"]:
            continue
        if b.t.time() > last_entry:
            return None
        if side == "long":
            ok = b.c > lv["hi"] and (not use_vwap or b.c > vw[i])
        else:
            ok = b.c < lv["lo"] and (not use_vwap or b.c < vw[i])
        if ok and min_rvol and history:
            rv = rel_volume(b, history)
            ok = rv is not None and rv >= min_rvol
        if ok:
            return i, b, vw[i]
    return None


def rel_volume(bar, history_sessions, lookback=20):
    """Bar volume / average volume at the same time of day over prior sessions."""
    t = bar.t.time()
    vols = []
    for day_bars in history_sessions[-lookback:]:
        for b in day_bars:
            if b.t.time() == t:
                vols.append(b.v)
                break
    vols = [v for v in vols if v]
    if not vols or not bar.v:
        return None
    return bar.v / (sum(vols) / len(vols))


def intraday_atr(bars, n=14):
    a = ind.atr(bars, n)
    return ind.last(a)


def stop_price(rule, side, entry, lv, trigger_bar, atr5=None):
    rule = str(rule).strip().lower()
    sgn = 1 if side == "long" else -1
    if rule == "mid":
        s = lv["mid"]
    elif rule == "range":
        s = lv["lo"] if side == "long" else lv["hi"]
    elif rule == "bar":
        s = trigger_bar.l if side == "long" else trigger_bar.h
    elif rule.startswith("atr:"):
        if not atr5:
            raise NSEError("atr stop needs intraday ATR")
        s = entry - sgn * float(rule[4:]) * atr5
    elif rule.startswith("pct:"):
        s = entry * (1 - sgn * float(rule[4:]) / 100)
    else:
        try:
            s = float(rule)
        except ValueError:
            raise NSEError("stop rule %r not understood (mid, range, bar, atr:1.5, pct:1, or a price)" % rule)
    # a valid tick price, just beyond the level (a broker rejects prices between ticks)
    return core.to_tick(s, "down" if side == "long" else "up")


def target_price(rule, side, entry, stop):
    rule = str(rule).strip().lower()
    sgn = 1 if side == "long" else -1
    risk = abs(entry - stop)
    if rule.endswith("r"):
        t = entry + sgn * float(rule[:-1]) * risk
    elif rule.startswith("pct:"):
        t = entry * (1 + sgn * float(rule[4:]) / 100)
    else:
        try:
            t = float(rule)
        except ValueError:
            raise NSEError("target rule %r not understood (1.5R, pct:2, or a price)" % rule)
    # a valid tick price, on the side that fills first
    return core.to_tick(t, "down" if side == "long" else "up")


def simulate_exit(bars, side, stop, target, flat_by):
    """Walk bars after the entry. A bar that touches both the stop and the target
    counts as the stop (the conservative call). A gap through a level fills at
    the bar's open. Returns (outcome, price, time)."""
    last = None
    for b in bars:
        if b.t.time() > flat_by:
            break
        last = b
        if side == "long":
            if b.o <= stop:
                return "stop", b.o, b.t
            if b.l <= stop:
                return "stop", stop, b.t
            if b.o >= target:
                return "target", b.o, b.t
            if b.h >= target:
                return "target", target, b.t
        else:
            if b.o >= stop:
                return "stop", b.o, b.t
            if b.h >= stop:
                return "stop", stop, b.t
            if b.o <= target:
                return "target", b.o, b.t
            if b.l <= target:
                return "target", target, b.t
    if last is None:
        return "open", None, None
    return "flat", last.c, last.t


def run_rule_on_day(day_bars, setup, side, stop_rule, target_rule, flat_by, last_entry,
                    day_open=None, prev_day=None, use_vwap=True, history=None, min_rvol=None):
    """Apply a full rule to one past session. Returns a dict, or None if it never fired."""
    lv = levels(setup, day_bars, day_open, prev_day)
    if not lv:
        return None
    trig = find_trigger(day_bars, lv, side, last_entry, use_vwap, history, min_rvol)
    if not trig:
        return None
    i, tb, _ = trig
    entry = tb.c
    atr5 = None
    if stop_rule.startswith("atr:"):
        atr5 = intraday_atr((history[-1] if history else []) + day_bars[: i + 1])
        if not atr5:
            return None
    stop = stop_price(stop_rule, side, entry, lv, tb, atr5)
    if (side == "long" and stop >= entry) or (side == "short" and stop <= entry):
        return None
    target = target_price(target_rule, side, entry, stop)
    outcome, px, t = simulate_exit(day_bars[i + 1:], side, stop, target, flat_by)
    if outcome == "open":
        return None
    return {"day": day_bars[0].t.date().isoformat(), "trigger": tb.t.strftime("%H:%M"),
            "entry": entry, "stop": stop, "target": target, "outcome": outcome,
            "exit": px, "exit_time": t.strftime("%H:%M")}
