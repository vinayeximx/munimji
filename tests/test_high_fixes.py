"""Tests for the five High findings in reports/phase1-audit.md (H1-H4 here; H5 is a browser
test in tests/ui) and for removing the two unused web APIs. Written before the fixes."""

import collections
import datetime
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from support import Isolated, daily_bars
from nse import backtest, core, data, entry, live, radar, research

# ETERNAL on 23 Oct 2026: opening-range breakout at 11:10, close 309.35, range mid 306.75
TRIGGER = {"symbol": "ETERNAL", "setup": "orb", "side": "long", "day": "2026-10-23", "status": "triggered",
           "entry": 309.35, "trigger_time": "11:10", "levels": {"hi": 308.85, "lo": 304.65, "mid": 306.75}}


class IntradayBuyNow(Isolated):
    """H1: 'Abhi lete toh' (if you buy now) must be priced at the price now, and must not
    appear once buying now no longer fits the plan."""

    NOW = "2026-10-23 13:00"

    def intraday_at(self, price, now=None):
        res = dict(TRIGGER, price=price)
        with mock.patch.object(entry, "check", return_value=(res, "head", ["! moved since the trigger"])), \
                mock.patch.object(data, "intraday", return_value=({}, collections.OrderedDict())), \
                mock.patch.object(data, "daily", return_value=({}, [])), \
                mock.patch.object(backtest, "history", return_value=([], [])), \
                mock.patch.dict("os.environ", {"NSE_NOW": now or self.NOW}):
            return research.intraday("ETERNAL", amount=10000)

    def test_buy_now_is_priced_at_the_current_price(self):
        tp = self.intraday_at(312.0)["today_plan"]
        self.assertEqual(tp["entry"], 312.0)
        self.assertEqual(tp["qty"], 32)
        self.assertEqual(tp["stop"], 306.75)
        self.assertLess(tp["loss"], -168)          # 32 x (306.75 - 312.00) before charges and slippage

    def test_no_buy_now_numbers_once_the_target_is_passed(self):
        x = self.intraday_at(316.70)                # the 2R target from the trigger was 314.55
        self.assertIsNone(x["today_plan"])
        self.assertIn("target", x["today_note"].lower())

    def test_no_buy_now_numbers_after_the_stop_broke(self):
        x = self.intraday_at(306.20)
        self.assertIsNone(x["today_plan"])
        self.assertIn("stop", x["today_note"].lower())

    def test_no_buy_now_numbers_when_the_market_is_closed(self):
        x = self.intraday_at(312.0, now="2026-10-24 12:00")       # Saturday
        self.assertIsNone(x["today_plan"])
        self.assertTrue(x["today_note"])

    def test_no_buy_now_numbers_after_the_entry_window(self):
        x = self.intraday_at(312.0, now="2026-10-23 14:45")       # entries end at 14:30
        self.assertIsNone(x["today_plan"])
        self.assertTrue(x["today_note"])


def _quote(price, chg):
    return {"price": price, "prev_close": price / (1 + chg / 100), "chg_pct": chg, "high": None, "low": None,
            "volume": None, "time": None}


class RadarFlags(Isolated):
    """H2: a pick with results in the next two sessions carries the date, for the warning.
    H4: in market hours a pick without a live quote is flagged stale."""

    NOW = "2026-10-23 13:00"            # Friday, market open; results on Monday 26 Oct

    def run_radar(self, quotes):
        bars = {s: daily_bars(400, seed=i + 1) for i, s in enumerate(("AAA", "BBB", "NIFTY"))}
        members = [{"symbol": s, "company": s + " Ltd", "industry": ""} for s in ("AAA", "BBB")]
        events = [{"symbol": "AAA", "company": "Aaa", "purpose": "Financial Results", "desc": "",
                   "date": datetime.date(2026, 10, 26)}]
        with mock.patch.object(data, "index_members", return_value=members), \
                mock.patch.object(data, "sec_bands", return_value={"AAA": {"series": "EQ"}, "BBB": {"series": "EQ"}}), \
                mock.patch.object(data, "daily", side_effect=lambda s, *a, **k: ({}, bars[s])), \
                mock.patch.object(data, "spark_quotes", return_value=quotes), \
                mock.patch.object(data, "announcements_all", return_value=[]), \
                mock.patch.object(data, "events", return_value=events), \
                mock.patch.object(data, "google_news", return_value=[]), \
                mock.patch.object(data, "news_query", return_value='"x"'), \
                mock.patch.object(live, "load", side_effect=core.NSEError("no intraday bars in tests")):
            rd = radar.Radar("nifty50")
            rd.run_once()
        return {x["symbol"]: x for x in rd.snap["ranked"]}

    def test_results_on_the_next_session_are_flagged(self):
        picks = self.run_radar({"AAA": _quote(110, 1.0), "BBB": _quote(120, 0.5), "NIFTY": _quote(22600, 0.2)})
        self.assertEqual(picks["AAA"].get("results"), "26 Oct")
        self.assertFalse(picks["BBB"].get("results"))

    def test_missing_quote_in_market_hours_is_flagged_stale(self):
        picks = self.run_radar({"AAA": _quote(110, 1.0), "NIFTY": _quote(22600, 0.2)})   # BBB's batch failed
        self.assertTrue(picks["BBB"].get("stale"))
        self.assertFalse(picks["AAA"].get("stale"))
        self.assertEqual([t for _, t in picks["BBB"]["why"] if t.startswith("Aaj")], [])


class ScoreWithoutQuote(unittest.TestCase):
    """H4: without a live quote, the previous session's move is never called 'Aaj' (today)."""

    def test_previous_session_is_not_called_today(self):
        p = {"close": 1000.0, "prev_close": 980.0, "atr": 25.0, "atr_pct": 2.5, "res": None, "trade": None,
             "days": {}, "setups": [], "trend": 0, "trend_why": []}
        _, why = radar.score(p, None, [], None, None, None, [], False, True)
        texts = [t for _, t in why]
        self.assertEqual([t for t in texts if t.startswith("Aaj")], [])
        self.assertTrue([t for t in texts if "live bhav nahi" in t.lower()])


class ResultsCalendarFailure(Isolated):
    """H3: when the results calendar can't be read, say so; never claim 'no results'."""

    NOW = "2026-10-23 13:00"

    def test_news_reports_a_failed_calendar(self):
        with mock.patch.object(data, "events_for", return_value=None), \
                mock.patch.object(data, "announcements", return_value=[]), \
                mock.patch.object(data, "news_query", return_value='"Tcs"'), \
                mock.patch.object(data, "google_news", return_value=[]):
            out = research.news("TCS", 48)
        self.assertIsNone(out["events"])
        self.assertIn("calendar", out["events_error"].lower())

    def test_news_for_a_bse_only_share_does_not_claim_no_results(self):
        with mock.patch.object(data, "symbol_master", return_value=[{"s": "ABC.BO", "n": "Abc", "ex": "BSE",
                                                                      "bse": "500001"}]), \
                mock.patch.object(data, "google_news", return_value=[]):
            out = research.news("ABC.BO", 48)
        self.assertIsNone(out["events"])
        self.assertTrue(out["events_error"])

    def test_guide_warns_when_the_calendar_is_missing(self):
        r = {"trend": {"bias": "NEUTRAL"}, "price": {"last": 100.0}, "estimate": {}, "events": None,
             "numbers": {"atr": 2.0, "rsi": 55, "ema50": 100, "ema200": 95, "atr_pct": 2.0,
                         "from_high_pct": 5.0, "from_low_pct": 20.0, "rs_nifty": {}},
             "levels": {"resistance": [], "support": []}, "history": {"same": None, "fwd": 10},
             "facts": {"t2t": False}, "delivery": [], "fundamentals": [], "verify": {}}
        pts = research.guide(r, core.DEFAULT_CONFIG)["points"]
        self.assertTrue([p for p in pts if "calendar" in p.lower()], pts)


class RemovedApis(Isolated):
    """The UI never calls /api/scan or /api/quote; they are removed (approved in Phase 2)."""

    def test_unused_scan_and_quote_apis_are_gone(self):
        from nse import web
        srv = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        for path in ("/api/scan?mode=bogus", "/api/quote?s=%20"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                opener.open(base + path, timeout=5)
            self.assertEqual(cm.exception.code, 404, path)


if __name__ == "__main__":
    unittest.main()
