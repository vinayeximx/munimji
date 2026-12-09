"""Test helpers: keep every test off the network, out of the real trader/ folder and,
when asked, on a fixed clock. Import this before nse in a test module."""

import datetime
import os
import random
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nse import core  # noqa: E402
from nse.data import Bar  # noqa: E402

IST = core.IST


class Isolated(unittest.TestCase):
    """A temporary trader folder, the 2026 holiday list, no network, and NSE_NOW = NOW."""

    NOW = None  # "YYYY-MM-DD HH:MM", or None for the real clock

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="nse-test-")
        self.addCleanup(shutil.rmtree, tmp, True)
        patches = [mock.patch.object(core, "TRADER", tmp),
                   mock.patch.object(core, "CACHE", os.path.join(tmp, "cache")),
                   mock.patch.object(core, "_holidays", dict(core.FALLBACK_HOLIDAYS)),
                   mock.patch.object(core, "http_get", side_effect=AssertionError("a test tried to use the network")),
                   mock.patch.dict(os.environ, {"NSE_NOW": self.NOW or ""})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)


def daily_bars(n=400, end=datetime.date(2026, 10, 22), start=100.0, drift=0.001, vol=0.01, seed=1,
               volume=2000000):
    """n weekday bars ending on `end`: a gentle, repeatable random walk."""
    rnd = random.Random(seed)
    days, d = [], end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= datetime.timedelta(days=1)
    out, c = [], start
    for day in reversed(days):
        o = c
        c = max(1.0, c * (1 + drift + rnd.gauss(0, vol)))
        h = max(o, c) * (1 + abs(rnd.gauss(0, vol / 2)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, vol / 2)))
        out.append(Bar(datetime.datetime.combine(day, core.OPEN, IST), round(o, 2), round(h, 2), round(l, 2),
                       round(c, 2), volume))
    return out
