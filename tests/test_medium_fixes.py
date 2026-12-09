"""Tests for Medium findings M5 (journal dates), M4 (NSE tick sizes) and M3 (BSE charges)
in reports/phase1-audit.md. Written before the fixes."""

import contextlib
import csv
import datetime
import io
import os
import random
import types
import unittest
from unittest import mock

from support import Isolated, daily_bars
from nse import charges, core, data, journal, radar, research, setups


class JournalDates(Isolated):
    """M5: a date typed as dd-mm-yyyy must still count towards today's loss limit."""

    NOW = "2026-10-24 16:00"

    def add(self, date):
        args = types.SimpleNamespace(action="add", symbol="SBIN", side="long", qty=100, entry=800.0, exit=780.0,
                                     product="MIS", setup="orb", note="", date=date, days=90)
        with contextlib.redirect_stdout(io.StringIO()):
            journal.run(args)

    def test_a_typed_date_is_stored_as_iso(self):
        self.add("24-10-2026")
        self.assertEqual(journal.load()[0]["date"], "2026-10-24")
        n, pnl = journal.today_summary(datetime.date(2026, 10, 24))
        self.assertEqual(n, 1)
        self.assertLess(pnl, -2000)

    def test_old_rows_with_typed_dates_still_count(self):
        with open(os.path.join(core.TRADER, "journal.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=journal.FIELDS)
            w.writeheader()
            w.writerow({"date": "24-10-2026", "symbol": "SBIN", "side": "long", "product": "MIS", "qty": 100,
                        "entry": 800, "exit": 780, "gross": -2000, "charges": 75.01, "net": -2075.01,
                        "setup": "orb", "note": ""})
        self.assertEqual(journal.today_summary(datetime.date(2026, 10, 24))[0], 1)


def nse_tick(price):
    """NSE's own tick bands for the cash market, from 15 Apr 2025."""
    return (0.01 if price < 250 else 0.05 if price < 1000 else 0.10 if price < 5000 else
            0.50 if price < 10000 else 1.00 if price < 20000 else 5.00)


def on_grid(px):
    t = nse_tick(px)
    return abs(px / t - round(px / t)) < 1e-6


class TickSizes(unittest.TestCase):
    """M4: every stop and target the user may type into the broker is a valid tick price."""

    def test_rounding_to_the_tick(self):
        self.assertEqual(core.to_tick(1727.925, "down"), 1727.9)
        self.assertEqual(core.to_tick(1767.16, "down"), 1767.1)
        self.assertEqual(core.to_tick(150.123, "down"), 150.12)
        self.assertEqual(core.to_tick(245.678, "down"), 245.65)     # near the Rs 250 band: the coarser tick
        self.assertEqual(core.to_tick(9000.3, "down"), 9000.0)
        self.assertEqual(core.to_tick(9000.3, "up"), 9001.0)
        self.assertEqual(core.to_tick(25000.7, "down"), 25000.0)
        self.assertEqual(core.to_tick(100.123, "down", bse=True), 100.1)

    def test_plan_stop_and_target_are_on_the_grid(self):
        rnd = random.Random(1)
        for _ in range(1000):
            lo = round(rnd.uniform(200, 3000) / 0.05) * 0.05
            hi = lo + round(rnd.uniform(1, 40) / 0.05) * 0.05
            entry = round(hi + 0.05 * rnd.randint(1, 20), 2)
            lv = {"hi": hi, "lo": lo, "mid": (hi + lo) / 2}
            stop = setups.stop_price("mid", "long", entry, lv, None)
            target = setups.target_price("2R", "long", entry, stop)
            self.assertTrue(on_grid(stop) and on_grid(target), (entry, stop, target))
            self.assertLess(stop, entry)

    def test_radar_stop_and_target_are_on_the_grid(self):
        m = radar.money({"price": 1741.0, "atr": 33.333, "trade": None, "days": {}}, 100000,
                        core.DEFAULT_CONFIG["charges"])
        self.assertTrue(on_grid(m["stop"]) and on_grid(m["target"]), (m["stop"], m["target"]))


class BseCharges(Isolated):
    """M3: a BSE-only share is charged BSE's own transaction fee for its scrip group
    (X, XT, Z, ZP: Rs 10,000 per crore = 0.1%), not NSE's 0.00307%."""

    NOW = "2026-10-24 12:00"

    def test_group_rates(self):
        r = core.DEFAULT_CONFIG["charges"]
        self.assertAlmostEqual(charges.for_bse(r, "X")["exchange_txn_pct"], 0.1)
        self.assertAlmostEqual(charges.for_bse(r, "SS")["exchange_txn_pct"], 1.0)
        self.assertAlmostEqual(charges.for_bse(r, "A")["exchange_txn_pct"], 0.00375)
        c = charges.round_trip(10000, 10000, "CNC", charges.for_bse(r, "X"))
        self.assertAlmostEqual(c["total"], 60.46, delta=0.02)

    def test_research_uses_the_bse_group_rate(self):
        bars = daily_bars(400, end=datetime.date(2026, 10, 23), seed=3)
        nifty = daily_bars(400, end=datetime.date(2026, 10, 23), seed=4, start=22000)
        last = bars[-1]
        bhav = {"ABC": {"code": "500001", "isin": "INE000A01011", "name": "Abc", "group": "X", "open": last.o,
                        "high": last.h, "low": last.l, "close": last.c, "prev_close": bars[-2].c,
                        "volume": last.v}}
        with mock.patch.object(data, "daily", side_effect=lambda s, *a, **k: ({}, nifty if s == "NIFTY" else bars)), \
                mock.patch.object(data, "latest_bse_bhav", return_value=(datetime.date(2026, 10, 23), bhav)):
            r = research.compute("ABC.BO", amount=10000)
        pn, px = r["pnl"], r["price"]["last"]
        s = core.DEFAULT_CONFIG["slippage_pct"] / 100     # the buy and the stop fill with slippage (M8)
        buy, out = px * (1 + s), pn["stop"] * (1 - s)
        _, _, nse_net = charges.trade_pnl("long", pn["qty"], buy, out, "CNC", core.DEFAULT_CONFIG["charges"])
        extra = pn["qty"] * (buy + out) * (0.1 - 0.00307) / 100 * 1.18      # fee difference plus GST
        self.assertAlmostEqual(nse_net - pn["loss"], extra, delta=0.05)


if __name__ == "__main__":
    unittest.main()
