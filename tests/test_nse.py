"""Offline tests for the maths. Run from C:\\Market:  python -m unittest discover -s tests -v"""

import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nse import charges, core, ind, setups, size  # noqa: E402
from nse.data import Bar  # noqa: E402

core._holidays = dict(core.FALLBACK_HOLIDAYS)   # no network in tests
IST = core.IST


def bar(hhmm, o, h, l, c, v=1000, day=datetime.date(2026, 10, 22)):
    hh, mm = map(int, hhmm.split(":"))
    return Bar(datetime.datetime.combine(day, datetime.time(hh, mm), IST), o, h, l, c, v)


class TestIndicators(unittest.TestCase):
    def test_rsi_matches_wilder_reference(self):
        # StockCharts' published RSI(14) worked example
        closes = [44.3389, 44.0902, 44.1497, 43.6124, 44.2779, 44.8264, 45.0955, 45.4245, 45.8433,
                  46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116,
                  46.2222, 45.6439]
        r = ind.rsi(closes, 14)
        self.assertAlmostEqual(r[14], 70.53, delta=0.05)
        self.assertAlmostEqual(r[15], 66.32, delta=0.05)
        self.assertAlmostEqual(r[18], 66.36, delta=0.1)
        self.assertAlmostEqual(r[19], 57.97, delta=0.1)

    def test_ema_seed_and_step(self):
        e = ind.ema([1, 2, 3, 4, 5, 6], 3)
        self.assertEqual(e[:2], [None, None])
        self.assertAlmostEqual(e[2], 2.0)
        self.assertAlmostEqual(e[3], 3.0)
        self.assertAlmostEqual(e[5], 5.0)

    def test_wilson(self):
        lo, hi = ind.wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=3)
        self.assertAlmostEqual(hi, 0.7634, places=3)

    def test_vwap_skips_zero_volume_bar(self):
        bs = [bar("09:15", 100, 101, 99, 100, 0), bar("09:20", 100, 102, 100, 101, 10)]
        self.assertAlmostEqual(ind.vwap(bs)[-1], (102 + 100 + 101) / 3)


class TestCharges(unittest.TestCase):
    def test_intraday_round_trip(self):
        rates = core.DEFAULT_CONFIG["charges"]
        c = charges.round_trip(100000, 101000, "MIS", rates)
        self.assertAlmostEqual(c["brokerage"], 40.0)              # Rs 20 cap each side
        self.assertAlmostEqual(c["stt"], 25.25)                   # 0.025% of the sell
        self.assertAlmostEqual(c["exchange"], 201000 * 0.00307 / 100)
        self.assertAlmostEqual(c["stamp"], 3.0)                   # 0.003% of the buy
        self.assertAlmostEqual(c["gst"], 0.18 * (40 + 201000 * 0.00307 / 100 + 0.201))
        self.assertAlmostEqual(c["total"], 82.97, delta=0.02)

    def test_small_order_brokerage_is_percent(self):
        c = charges.round_trip(10000, 10000, "MIS", core.DEFAULT_CONFIG["charges"])
        self.assertAlmostEqual(c["brokerage"], 6.0)               # 0.03% of 10,000 = 3 per side

    def test_short_pnl_sign(self):
        g, ch, net = charges.trade_pnl("short", 10, 100, 95, "MIS", core.DEFAULT_CONFIG["charges"])
        self.assertAlmostEqual(g, 50)
        self.assertLess(net, g)

    def test_breakeven_above_entry(self):
        be = charges.breakeven_move("long", 20, 1908.4, "MIS", core.DEFAULT_CONFIG["charges"])
        self.assertGreater(be, 1908.4)
        self.assertGreaterEqual(charges.trade_pnl("long", 20, 1908.4, be, "MIS",
                                                  core.DEFAULT_CONFIG["charges"])[2], -0.01)


class TestSetups(unittest.TestCase):
    def setUp(self):
        self.bars = [bar("09:15", 100, 101, 99.5, 100.5), bar("09:20", 100.5, 101.2, 100, 100.8),
                     bar("09:25", 100.8, 101.0, 100.2, 100.9), bar("09:30", 100.9, 101.6, 100.8, 101.5),
                     bar("09:35", 101.5, 102.0, 101.4, 101.9), bar("09:40", 101.9, 103.5, 101.8, 103.4)]

    def test_opening_range_includes_official_open(self):
        lv = setups.opening_range(self.bars, day_open=101.5)
        self.assertEqual(lv["hi"], 101.5)
        self.assertEqual(lv["lo"], 99.5)
        lv2 = setups.opening_range(self.bars)
        self.assertEqual(lv2["hi"], 101.2)

    def test_trigger_first_close_above(self):
        lv = setups.opening_range(self.bars)
        i, b, _ = setups.find_trigger(self.bars, lv, "long", datetime.time(14, 30))
        self.assertEqual(b.t.strftime("%H:%M"), "09:30")

    def test_trigger_respects_entry_window(self):
        lv = setups.opening_range(self.bars)
        self.assertIsNone(setups.find_trigger(self.bars, lv, "long", datetime.time(9, 25)))

    def test_both_levels_in_one_bar_counts_as_stop(self):
        after = [bar("09:35", 101.5, 104, 100, 102)]
        out, px, _ = setups.simulate_exit(after, "long", stop=100.5, target=103.5, flat_by=datetime.time(15, 10))
        self.assertEqual((out, px), ("stop", 100.5))

    def test_gap_through_stop_fills_at_open(self):
        after = [bar("09:35", 99.0, 99.5, 98.5, 99.2)]
        out, px, _ = setups.simulate_exit(after, "long", stop=100.5, target=103.5, flat_by=datetime.time(15, 10))
        self.assertEqual((out, px), ("stop", 99.0))

    def test_flat_at_time(self):
        after = [bar("15:05", 101, 101.2, 100.9, 101.1), bar("15:10", 101.1, 101.3, 101.0, 101.2),
                 bar("15:15", 101.2, 110, 101, 109)]
        out, px, t = setups.simulate_exit(after, "long", 100, 105, datetime.time(15, 10))
        self.assertEqual((out, px, t.strftime("%H:%M")), ("flat", 101.2, "15:10"))

    def test_stop_and_target_rules(self):
        lv = {"hi": 101.2, "lo": 99.5, "mid": 100.35}
        tb = self.bars[3]
        self.assertEqual(setups.stop_price("mid", "long", 101.5, lv, tb), 100.35)
        self.assertEqual(setups.stop_price("range", "long", 101.5, lv, tb), 99.5)
        self.assertEqual(setups.stop_price("bar", "long", 101.5, lv, tb), 100.8)
        self.assertEqual(setups.target_price("2R", "long", 101.5, 100.5), 103.5)
        self.assertEqual(setups.target_price("2R", "short", 100.0, 101.0), 98.0)


class TestCalendarAndSizing(unittest.TestCase):
    def test_holidays(self):
        self.assertFalse(core.is_trading_day(datetime.date(2026, 10, 20)))   # Dussehra
        self.assertTrue(core.is_trading_day(datetime.date(2026, 10, 23)))
        self.assertEqual(core.prev_trading_day(datetime.date(2026, 10, 21)), datetime.date(2026, 10, 19))
        self.assertEqual(core.next_trading_day(datetime.date(2026, 11, 9)), datetime.date(2026, 11, 11))

    def test_inr_grouping(self):
        self.assertEqual(core.inr(1234567.891), "Rs 12,34,567.89")
        self.assertEqual(core.inr(-500, 0), "-Rs 500")

    def test_size_never_exceeds_risk(self):
        cfg = dict(core.DEFAULT_CONFIG)
        for entry, stop in ((1908.4, 1887.75), (250.0, 249.2), (3600, 3540)):
            q, _ = size.qty_for("long", entry, stop, cfg)
            d = size.describe("long", q, entry, stop, entry + 2 * (entry - stop), cfg)
            self.assertLessEqual(-d["loss_at_stop_net"], cfg["risk_per_trade"])
            if q * entry + entry <= cfg["capital"]:
                d2 = size.describe("long", q + 1, entry, stop, entry + 2 * (entry - stop), cfg)
                self.assertGreater(-d2["loss_at_stop_net"], cfg["risk_per_trade"] * 0.98)


if __name__ == "__main__":
    unittest.main()
