"""Shared plumbing: paths, config, HTTP with cache, IST time, NSE calendar."""

import datetime
import gzip
import hashlib
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRADER = os.path.join(ROOT, "trader")
CACHE = os.path.join(TRADER, "cache")

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30), "IST")
OPEN = datetime.time(9, 15)
CLOSE = datetime.time(15, 30)
PRE_OPEN = datetime.time(9, 0)
# Yahoo's NSE 5-minute bars are reliable from 09:15 to the 15:10 bar. The
# 15:15 and 15:20 bars are usually empty and the 15:25 bar carries NSE's
# closing price, so intraday logic stops at the 15:10 bar.
LAST_RELIABLE_BAR = datetime.time(15, 10)

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")


class NSEError(Exception):
    """A clear, user-facing error."""


# ---------------------------------------------------------------- time

def now_ist():
    """Current IST time. Set NSE_NOW="YYYY-MM-DD HH:MM" to replay a moment."""
    fake = os.environ.get("NSE_NOW", "").strip()
    if fake:
        try:
            return datetime.datetime.strptime(fake, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
        except ValueError:
            raise NSEError("NSE_NOW must look like 2026-10-23 10:15, got %r" % fake)
    return datetime.datetime.now(IST)


def today_ist():
    return now_ist().date()


def is_replay():
    return bool(os.environ.get("NSE_NOW", "").strip())


def mode_label(day, now):
    """How fresh the shown session is: LIVE, REPLAY (NSE_NOW) or LAST SESSION."""
    if is_replay():
        return "REPLAY as of %s" % now.strftime("%d %b %H:%M")
    if day == now.date() and market_phase(now)[0] == "open":
        return "LIVE"
    return "LAST SESSION, market closed"


def from_ts(ts):
    return datetime.datetime.fromtimestamp(ts, IST)


def parse_hhmm(s):
    try:
        h, m = s.strip().split(":")
        return datetime.time(int(h), int(m))
    except (ValueError, AttributeError):
        raise NSEError("time must look like 09:30, got %r" % (s,))


def parse_date(s):
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y"):
        try:
            return datetime.datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            pass
    raise NSEError("date must look like 2026-10-23, got %r" % (s,))


# ---------------------------------------------------------------- files

def ensure_dirs():
    os.makedirs(CACHE, exist_ok=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as e:
        raise NSEError("%s is not valid JSON: %s" % (path, e))


def _replace(src, dst, tries=6):
    """os.replace, retried briefly: on Windows it fails while another thread has dst open."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.02 * (i + 1))


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())   # one temp file per writer
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False, default=str)
        fh.write("\n")
    _replace(tmp, path)


def trader_path(name):
    return os.path.join(TRADER, name)


# ---------------------------------------------------------------- config

DEFAULT_CONFIG = {
    "_note": "Your limits. Money in rupees. Edit freely; missing keys use defaults.",
    "capital": 100000,
    "risk_per_trade": 500,
    "daily_loss_limit": 1500,
    "max_trades_per_day": 3,
    "min_reward_risk": 1.5,
    "entry_window": ["09:30", "14:30"],
    "flat_by": "15:10",
    "leverage": 1,
    "max_position_pct": 100,
    "allow_short": False,
    "block_results_days": 1,
    "block_no_edge": True,
    "min_price": 50,
    "min_turnover_cr": 10,
    "slippage_pct": 0.05,
    "broker": "zerodha",
    "_web_note": "Online link (Cloudflare tunnel) works only after web_password (8+ characters) is set. "
                 "web_hosts: your own domain names, e.g. [\"munimji.in\"].",
    "web_password": "",
    "web_hosts": [],
    "charges": {
        "_source": "zerodha.com/charges, checked 2026-10-23. Update if your broker differs.",
        "brokerage_pct": 0.03,
        "brokerage_cap": 20,
        "delivery_brokerage": 0,
        "stt_intraday_sell_pct": 0.025,
        "stt_delivery_pct": 0.1,
        "exchange_txn_pct": 0.00307,
        "sebi_per_crore": 10,
        "stamp_intraday_buy_pct": 0.003,
        "stamp_delivery_buy_pct": 0.015,
        "gst_pct": 18,
        "dp_charge_per_sell": 15.34,
        "_bse_source": "BSE bills its own transaction charge by scrip group (zerodha.com/charges, checked 2026-10-24)",
        "bse_txn_pct": 0.00375,
        "bse_group_txn_pct": {"X": 0.1, "XT": 0.1, "Z": 0.1, "ZP": 0.1, "SS": 1.0, "ST": 1.0,
                              "M": 0.00275, "MT": 0.00275, "TS": 0.00275, "MS": 0.00275}
    }
}


def load_config():
    path = trader_path("config.json")
    user = read_json(path)
    if user is None:
        write_json(path, DEFAULT_CONFIG)
        user = {}
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    # On a cloud server (such as Render) the password and the site's name come from environment
    # variables, so they never sit in a file in the code repository.
    if os.environ.get("WEB_PASSWORD"):
        cfg["web_password"] = os.environ["WEB_PASSWORD"]
    extra = [h.strip() for h in os.environ.get("WEB_HOSTS", "").split(",") if h.strip()]
    if os.environ.get("RENDER_EXTERNAL_HOSTNAME"):      # Render sets this to the app's own name
        extra.append(os.environ["RENDER_EXTERNAL_HOSTNAME"].strip())
    if extra:
        cfg["web_hosts"] = list(cfg.get("web_hosts") or []) + extra
    return cfg


# ---------------------------------------------------------------- http

def _cache_file(key):
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
    return os.path.join(CACHE, h + ".bin")


def prune_cache(max_age_days=14):
    """Delete cached answers older than max_age_days (anything needed again is re-downloaded).
    Returns how many files were removed."""
    cutoff, n = time.time() - max_age_days * 86400, 0
    try:
        names = os.listdir(CACHE)
    except FileNotFoundError:
        return 0
    for name in names:
        p = os.path.join(CACHE, name)
        try:
            if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                os.remove(p)
                n += 1
        except OSError:
            pass                # in use right now: next time
    return n


class _Gate:
    """Spaces the requests to each host, and pauses a host for everyone after it answers 429
    (too many requests), so a busy radar does not get this computer's IP blocked."""

    def __init__(self, gap=0.15, cooldown=20.0):
        self.gap, self.cooldown = gap, cooldown
        self.lock = threading.Lock()
        self.next = {}

    def wait_time(self, host, now):
        """Seconds to wait before this request; books the next slot."""
        with self.lock:
            t = max(now, self.next.get(host, 0.0))
            self.next[host] = t + self.gap
            return t - now

    def penalise(self, host, now):
        with self.lock:
            self.next[host] = max(self.next.get(host, 0.0), now + self.cooldown)


_gate = _Gate()


def http_get(url, params=None, headers=None, ttl=0, retries=3, timeout=25):
    """GET bytes. ttl > 0 caches the answer on disk for ttl seconds (-1: forever)."""
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    cf = _cache_file(url)
    if ttl and os.path.exists(cf):
        age = time.time() - os.path.getmtime(cf)
        if ttl < 0 or age < ttl:
            with open(cf, "rb") as fh:
                return fh.read()
    hdr = {"User-Agent": BROWSER_UA, "Accept": "*/*", "Accept-Language": "en-IN,en;q=0.9",
           "Accept-Encoding": "gzip"}
    hdr.update(headers or {})
    host = urllib.parse.urlsplit(url).netloc
    last = None
    for attempt in range(retries):
        try:
            wait = _gate.wait_time(host, time.time())
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            if ttl:
                tmp = "%s.%d.%d.tmp" % (cf, os.getpid(), threading.get_ident())
                try:
                    ensure_dirs()
                    with open(tmp, "wb") as fh:
                        fh.write(body)
                    _replace(tmp, cf)
                except OSError:
                    # a cache write that fails (file busy on Windows) must not fail a good download
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
            return body
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                _gate.penalise(host, time.time())     # every thread now waits before asking this host again
                continue
            if e.code in (500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(1.0 * (attempt + 1))
    if isinstance(last, urllib.error.HTTPError):
        raise last
    raise NSEError("network problem reaching %s: %s" % (urllib.parse.urlsplit(url).netloc, last))


def get_json(url, **kw):
    body = http_get(url, **kw)
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise NSEError("%s did not answer with JSON" % urllib.parse.urlsplit(url).netloc)


# ---------------------------------------------------------------- NSE calendar

# NSE capital-market trading holidays 2026, from nseindia.com/api/holiday-master
# on 2026-10-23. Used only when the live list cannot be fetched.
FALLBACK_HOLIDAYS = {
    "2026-01-15": "Municipal Corporation Election - Maharashtra",
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali-Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
}

_holidays = None
_holidays_day = None     # the day the list was loaded (None: set by hand, e.g. in tests)


def holidays():
    """{'YYYY-MM-DD': name} for NSE equity (CM segment), live list cached 7 days on disk and
    reloaded once a day in memory, so an app left running picks up next year's list."""
    global _holidays, _holidays_day
    if _holidays is not None and (_holidays_day is None or _holidays_day == today_ist()):
        return _holidays
    out = dict(FALLBACK_HOLIDAYS)
    try:
        d = get_json("https://www.nseindia.com/api/holiday-master?type=trading",
                     headers={"Referer": "https://www.nseindia.com/"}, ttl=7 * 86400)
        for row in d.get("CM", []):
            day = datetime.datetime.strptime(row["tradingDate"], "%d-%b-%Y").date()
            if day.weekday() < 5:
                out[day.isoformat()] = row.get("description", "holiday")
    except Exception:
        pass
    _holidays, _holidays_day = out, today_ist()
    return out


def is_trading_day(day):
    return day.weekday() < 5 and day.isoformat() not in holidays()


def holiday_name(day):
    if day.weekday() >= 5:
        return "weekend"
    return holidays().get(day.isoformat())


def prev_trading_day(day):
    d = day - datetime.timedelta(days=1)
    while not is_trading_day(d):
        d -= datetime.timedelta(days=1)
    return d


def next_trading_day(day):
    d = day + datetime.timedelta(days=1)
    while not is_trading_day(d):
        d += datetime.timedelta(days=1)
    return d


def market_phase(now=None):
    """('open'|'pre-open'|'closed', note)."""
    now = now or now_ist()
    d = now.date()
    if not is_trading_day(d):
        return "closed", "NSE closed today (%s). Next session %s." % (
            holiday_name(d), next_trading_day(d).strftime("%a %d %b"))
    t = now.time()
    if t < PRE_OPEN:
        return "closed", "Market opens at 09:15 IST (pre-open 09:00)."
    if t < OPEN:
        return "pre-open", "Pre-open session. Normal trading starts 09:15 IST."
    if t < CLOSE:
        return "open", "Market open (09:15-15:30 IST)."
    return "closed", "Market closed for today. Next session %s." % (
        next_trading_day(d).strftime("%a %d %b"))


# ---------------------------------------------------------------- NSE price rules

# NSE cash-market tick sizes by price band, from 15 Apr 2025: (below this price, tick).
# NSE fixes a share's band from the previous month's close, so the band of a price 20%
# higher is used: a coarser tick is a multiple of every finer one, so the price stays
# valid even if the share has since moved into a lower band.
TICK_BANDS = ((250, 0.01), (1000, 0.05), (5000, 0.10), (10000, 0.50), (20000, 1.00))


def tick_size(price, bse=False):
    p = price * 1.2
    tick = next((t for limit, t in TICK_BANDS if p < limit), 5.00)
    return max(tick, 0.05) if bse else tick


def to_tick(price, side="nearest", bse=False):
    """price on a valid tick: side 'down', 'up' or 'nearest' (a long's stop and target go down)."""
    t = tick_size(price, bse)
    n = price / t
    n = math.floor(n + 1e-9) if side == "down" else math.ceil(n - 1e-9) if side == "up" else round(n)
    return round(n * t, 2)


# ---------------------------------------------------------------- formatting

def inr(x, dec=2):
    """Indian digit grouping: 1,23,456.78"""
    if x is None:
        return "-"
    neg = x < 0
    s = ("%." + str(dec) + "f") % abs(x)
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    out = whole + ("." + frac if frac else "")
    return ("-" if neg else "") + "Rs " + out


def pct(x, dec=2):
    return "-" if x is None else ("%+." + str(dec) + "f%%") % x


def num(x, dec=2):
    return "-" if x is None else ("%." + str(dec) + "f") % x


def hr(title=""):
    line = "-" * 64
    return line if not title else "== %s %s" % (title, "=" * max(3, 60 - len(title)))
