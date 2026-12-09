"""Market phase, next holidays, and the limits in trader/config.json."""

from . import core
from .core import inr


def run(args):
    now = core.now_ist()
    phase, note = core.market_phase(now)
    cfg = core.load_config()
    print(core.hr("NSE status"))
    print("Now        %s IST" % now.strftime("%a %d %b %Y %H:%M"))
    print("Market     %s. %s" % (phase.upper(), note))
    up = sorted((d, n) for d, n in core.holidays().items() if d >= now.date().isoformat())[:4]
    if up:
        print("Holidays   " + "; ".join("%s %s" % (d, n) for d, n in up))
    print()
    print(core.hr("Your limits (trader/config.json)"))
    print("Capital %s | max loss/trade %s | daily loss limit %s | max %d trades/day" % (
        inr(cfg["capital"], 0), inr(cfg["risk_per_trade"], 0), inr(cfg["daily_loss_limit"], 0),
        cfg["max_trades_per_day"]))
    print("Min reward:risk %.1f | entries %s-%s | flat by %s | leverage %gx | shorts %s" % (
        cfg["min_reward_risk"], cfg["entry_window"][0], cfg["entry_window"][1], cfg["flat_by"],
        cfg["leverage"], "on" if cfg["allow_short"] else "off"))
