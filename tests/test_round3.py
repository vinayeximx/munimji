"""Round 3 (the remaining Medium and Low findings in reports/phase1-audit.md):
M7-M11 and M13 (engine), L2, L5, L7-L11 and L17 (plumbing). Written before the fixes."""

import contextlib
import csv
import datetime
import io
import json
import os
import threading
import types
import unittest
import urllib.error
from unittest import mock

from support import IST, Isolated, daily_bars
from nse import charges, core, data, journal, radar, research, risk
from nse.data import Bar

REAL_HTTP_GET = core.http_get        # captured before any test patches it


def _stub_compute(sym="ABC", bars=None, amount=10000):
    bars = bars or daily_bars(400, end=datetime.date(2026, 10, 23), seed=3)
    nifty = daily_bars(400, end=datetime.date(2026, 10, 23), seed=4, start=22000)
    with mock.patch.object(data, "daily", side_effect=lambda s, *a, **k: ({}, nifty if s == "NIFTY" else bars)):
        return research.compute(sym, amount=amount)


class OnePlan(Isolated):
    """M7: the card, its plan text and the CLI use one plan (5 sessions).
    M8: the loss at stop includes slippage, and the worst past case is shown.
    M9: the plan text checks the user's own max loss per trade."""

    NOW = "2026-10-24 12:00"

    def test_plan_text_matches_the_pnl_block(self):
        r = _stub_compute()
        m = r["pnl"]
        plan = " ".join(r["guide"]["plan"])
        self.assertIn("%.2f" % m["stop"], plan)
        self.assertIn("%.2f" % m["target"], plan)
        self.assertIn("max %d session" % radar.HOLD, plan)
        self.assertNotIn("swing", r["estimate"])

    def test_cli_prints_the_same_plan(self):
        r = _stub_compute()
        args = types.SimpleNamespace(symbol="ABC", amount=10000, fwd=10, no_fundamentals=True)
        out = io.StringIO()
        with mock.patch.object(research, "compute", return_value=r), contextlib.redirect_stdout(out):
            from nse import analyze
            analyze.run(args)
        self.assertIn("max %d sessions" % radar.HOLD, out.getvalue())
        self.assertIn("%.2f" % r["pnl"]["stop"], out.getvalue())

    def test_loss_includes_slippage_and_worst_case(self):
        pick = {"price": 1000.0, "atr": 20.0, "days": {},
                "trade": {"n": 30, "avg_r": 0.2, "target_pct": 40, "stop_pct": 30, "worst_r": -1.8}}
        rates = core.DEFAULT_CONFIG["charges"]
        exact = radar.money(pick, 100000, rates, slip_pct=0)
        slipped = radar.money(pick, 100000, rates, slip_pct=0.05)
        self.assertLess(slipped["loss"], exact["loss"])
        self.assertLess(slipped["worst"], slipped["loss"])           # a gap can cost more than the stop

    def test_plan_text_checks_the_users_max_loss(self):
        r = _stub_compute(amount=200000)
        cfg = dict(core.DEFAULT_CONFIG, risk_per_trade=500)
        plan = " ".join(research.guide(r, cfg)["plan"])
        self.assertIn("500", plan)
        self.assertIn("had se zyada", plan)


class PatchSource(Isolated):
    """M10: a missing Yahoo session filled from Yahoo's own quote must not be called an NSE match."""

    NOW = "2026-10-23 18:30"

    def daily_with(self, bhav):
        bars = daily_bars(30, end=datetime.date(2026, 10, 22))
        meta = {"regularMarketTime": int(datetime.datetime(2026, 10, 23, 15, 30, tzinfo=IST).timestamp()),
                "regularMarketPrice": 101.0, "regularMarketDayHigh": 102.0, "regularMarketDayLow": 99.0,
                "regularMarketVolume": 5000}
        with mock.patch.object(data, "chart", side_effect=lambda s, interval="1d", *a, **k:
                               (meta, bars if interval == "1d" else [])), \
                mock.patch.object(data, "bhav_full", return_value=bhav):
            return data.daily("ABC", "1mo")[0]

    def test_patch_from_yahoo_quote_is_labelled(self):
        self.assertEqual(self.daily_with(None).get("patched_from"), "Yahoo quote")

    def test_patch_from_bhavcopy_is_labelled(self):
        bhav = {"ABC": {"open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 5000}}
        self.assertEqual(self.daily_with(bhav).get("patched_from"), "NSE bhavcopy")


class HonestStatistics(unittest.TestCase):
    """M11: a trade found at a day's close is entered at the next open, and overlapping
    windows are not counted as separate past cases."""

    def bars(self, rows):
        day = datetime.date(2026, 1, 1)
        return [Bar(datetime.datetime.combine(day + datetime.timedelta(days=k), core.OPEN, IST), *row)
                for k, row in enumerate(rows)]

    def test_entry_is_the_next_open(self):
        b = self.bars([(100, 101, 99, 100, 1), (103, 104, 102, 103, 1), (103, 111, 102, 110, 1),
                       (110, 110, 109, 109, 1)])
        a14 = [5.0] * len(b)
        trades = research._atr_trades(b, a14, [0], hold=3)
        self.assertEqual(trades[0][0], "time")
        self.assertAlmostEqual(trades[0][1], 1.2)      # (109 - 103) / 5

    def test_spaced_samples(self):
        self.assertEqual(research._spaced([0, 1, 2, 3, 10, 11, 20], 5), [0, 10, 20])


class HistoryWindows(Isolated):
    """M11: 'N days looked like today' counts windows that do not overlap."""

    NOW = "2026-10-24 12:00"

    def test_history_counts_only_separate_windows(self):
        r = _stub_compute()
        self.assertLessEqual(r["history"]["base"]["n"], 400 // r["history"]["fwd"] + 1)


class NewsLinks(Isolated):
    """L5: only http(s) links reach the page."""

    NOW = "2026-10-23 13:00"

    def test_non_web_links_are_dropped(self):
        item = {"time": datetime.datetime(2026, 10, 23, 12, 0, tzinfo=IST), "title": "x", "source": "y",
                "link": "javascript:alert(1)"}
        with mock.patch.object(data, "events_for", return_value=[]), \
                mock.patch.object(data, "announcements", return_value=[]), \
                mock.patch.object(data, "news_query", return_value='"x"'), \
                mock.patch.object(data, "google_news", return_value=[item]):
            out = research.news("TCS", 48)
        self.assertEqual(out["headlines"][0]["link"], "")


class RadarAlertsByDay(Isolated):
    """L11: yesterday's alerts are not shown as today's."""

    NOW = "2026-10-23 13:00"

    def test_only_todays_alerts(self):
        rd = radar.Radar("nifty50")
        rd.alerts.append({"t": "10:00", "d": "2026-10-22", "level": "high", "text": "STOP: old", "symbol": "A", "id": "1"})
        rd._alert("high", "STOP: new", "B")
        alerts = rd.view(10000, core.DEFAULT_CONFIG)["alerts"]
        self.assertEqual([a["text"] for a in alerts], ["STOP: new"])


class RiskMessages(Isolated):
    """L10: the capital check prints the capital it checked, and open trades are mentioned."""

    NOW = "2026-10-23 13:00"

    def test_capital_message_and_open_trades(self):
        o = {"symbol": "SBIN", "side": "long", "qty": 50, "entry": 1200.0, "stop": 1190.0, "target": 1220.0,
             "flat_by": "15:10", "day": "2026-10-23", "loss_at_stop_net": -520.0, "rr_net": 1.9,
             "charges_at_stop": 30.0, "margin": 60000.0, "capital": 50000.0}
        with mock.patch.object(data, "sec_bands", return_value={}), \
                mock.patch.object(data, "events_for", return_value=[]):
            checks = {c["check"]: c["detail"] for c in risk.check_order(o, core.DEFAULT_CONFIG, None,
                                                                         core.now_ist())}
        self.assertIn("50,000", checks["capital"])
        self.assertIn("open", checks["daily loss limit"].lower())


class SafeFileWrites(Isolated):
    """L2: two writers of one JSON file must not fail."""

    def test_concurrent_writes(self):
        path = os.path.join(core.TRADER, "symbols.json")
        errors = []

        def w():
            for _ in range(30):
                try:
                    core.write_json(path, [{"s": "X%d" % j} for j in range(2000)])
                except Exception as e:      # noqa: BLE001 - the test counts any failure
                    errors.append(type(e).__name__)
        ts = [threading.Thread(target=w) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(len(json.load(fh)), 2000)


class CacheHousekeeping(Isolated):
    """L7: fundamentals reuse their daily cache, and old cache files are pruned."""

    def test_fundamentals_url_is_stable_within_a_day(self):
        urls = []
        times = [datetime.datetime(2026, 10, 23, 10, 0, 1, tzinfo=IST), datetime.datetime(2026, 10, 23, 10, 0, 9, tzinfo=IST)]
        with mock.patch.object(core, "now_ist", side_effect=times), \
                mock.patch.object(core, "get_json", side_effect=lambda url, **k: urls.append((url, k["params"])) or {}):
            data.fundamentals("TCS")
            data.fundamentals("TCS")
        self.assertEqual(urls[0], urls[1])

    def test_prune_cache(self):
        os.makedirs(core.CACHE, exist_ok=True)
        old, new = os.path.join(core.CACHE, "old.bin"), os.path.join(core.CACHE, "new.bin")
        for p in (old, new):
            with open(p, "wb") as fh:
                fh.write(b"x")
        t = datetime.datetime.now().timestamp() - 30 * 86400
        os.utime(old, (t, t))
        self.assertEqual(core.prune_cache(14), 1)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))


class CloseTtl(Isolated):
    """L8: just after 15:30 a cached daily chart is refreshed soon, so the official close shows."""

    def ttl_at(self, now):
        with mock.patch.dict(os.environ, {"NSE_NOW": now}):
            return data._ttl(False)

    def test_ttl(self):
        self.assertEqual(self.ttl_at("2026-10-23 11:00"), 300)
        self.assertEqual(self.ttl_at("2026-10-23 15:40"), 300)
        self.assertEqual(self.ttl_at("2026-10-23 18:00"), 3600)
        self.assertEqual(self.ttl_at("2026-10-24 15:40"), 3600)      # Saturday


class HolidayRefresh(Isolated):
    """L9: a long-running app reloads the holiday list on a new day."""

    NOW = "2026-10-24 12:00"

    def test_reload_on_a_new_day(self):
        live = {"CM": [{"tradingDate": "26-Jan-2027", "description": "Republic Day"}]}
        with mock.patch.object(core, "_holidays_day", datetime.date(2026, 10, 23)), \
                mock.patch.object(core, "get_json", return_value=live):
            self.assertIn("2027-01-26", core.holidays())


class JournalDamage(Isolated):
    """L17: one damaged row in journal.csv must not crash the risk check."""

    def test_damaged_row_is_skipped(self):
        with open(os.path.join(core.TRADER, "journal.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=journal.FIELDS)
            w.writeheader()
            w.writerow({"date": "2026-10-24", "symbol": "SBIN", "side": "long", "product": "MIS", "qty": "abc",
                        "entry": 800, "exit": 780, "gross": -2000, "charges": 75, "net": -2075, "setup": "", "note": ""})
            w.writerow({"date": "2026-10-24", "symbol": "TCS", "side": "long", "product": "MIS", "qty": 10,
                        "entry": 2500, "exit": 2510, "gross": 100, "charges": 20, "net": 80, "setup": "", "note": ""})
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(journal.today_summary(datetime.date(2026, 10, 24)), (1, 80.0))


class RateGate(unittest.TestCase):
    """M13: requests to one host are spaced, and a host that answers 429 is paused for everyone."""

    def test_gate(self):
        g = core._Gate(gap=0.5, cooldown=10)
        self.assertEqual(g.wait_time("h", 100.0), 0)
        self.assertAlmostEqual(g.wait_time("h", 100.0), 0.5)
        self.assertAlmostEqual(g.wait_time("h", 100.2), 0.8)
        g.penalise("h", 101.0)
        self.assertAlmostEqual(g.wait_time("h", 101.0), 10.0)
        self.assertEqual(g.wait_time("other", 101.0), 0)

    def test_429_pauses_the_host(self):
        sleeps = []

        class Resp(io.BytesIO):
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        answers = [urllib.error.HTTPError("https://h.example/x", 429, "Too Many", {}, None), Resp(b"ok")]
        with mock.patch.object(core, "_gate", core._Gate(gap=0, cooldown=7)), \
                mock.patch("urllib.request.urlopen", side_effect=answers), \
                mock.patch("time.sleep", side_effect=sleeps.append):
            self.assertEqual(REAL_HTTP_GET("https://h.example/x"), b"ok")
        self.assertGreater(sum(sleeps), 6.9)          # the 7-second pause, minus the time the code itself took


if __name__ == "__main__":
    unittest.main()


class BadExchangeFile(Isolated):
    """I5: a web page sent instead of a bhavcopy is not kept in the cache as that day's file."""

    def test_html_instead_of_csv_is_not_kept(self):
        day = datetime.date(2026, 10, 22)
        url = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_%s_F_0000.CSV" % \
            day.strftime("%Y%m%d")
        os.makedirs(core.CACHE, exist_ok=True)
        with open(core._cache_file(url), "wb") as fh:
            fh.write(b"<html>BSE home page</html>")
        with mock.patch.object(core, "http_get", side_effect=lambda u, **k: open(core._cache_file(u), "rb").read()):
            self.assertIsNone(data.bse_bhav(day))
        self.assertFalse(os.path.exists(core._cache_file(url)))
