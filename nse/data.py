"""Data sources: Yahoo Finance (NSE charts), NSE archives and NSE's public API,
Google News RSS. Every function returns plain Python data."""

import collections
import concurrent.futures
import csv
import datetime
import email.utils
import io
import os
import re
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from . import core
from .core import IST, NSEError

Bar = collections.namedtuple("Bar", "t o h l c v")

INDEX_YAHOO = {"NIFTY": "^NSEI", "NIFTY50": "^NSEI", "BANKNIFTY": "^NSEBANK",
               "FINNIFTY": "NIFTY_FIN_SERVICE.NS", "NIFTYIT": "^CNXIT", "SENSEX": "^BSESN"}

INDEX_FILES = {
    "nifty50": "ind_nifty50list", "next50": "ind_niftynext50list",
    "nifty100": "ind_nifty100list", "nifty200": "ind_nifty200list",
    "nifty500": "ind_nifty500list", "midcap150": "ind_niftymidcap150list",
    "smallcap250": "ind_niftysmallcap250list",
}
INDEX_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}

NSE_ARCHIVE = "https://nsearchives.nseindia.com"
NSE_API = "https://www.nseindia.com/api/"


# ---------------------------------------------------------------- symbols

def clean_symbol(sym):
    s = (sym or "").strip().upper()
    if s.endswith(".NS"):
        s = s[:-3]
    if not re.match(r"^[\^A-Z0-9&\-_.]{1,25}$", s):
        raise NSEError("%r does not look like an NSE symbol (try RELIANCE, TCS, M&M)" % sym)
    return s


def ysym(sym):
    s = clean_symbol(sym)
    if s in INDEX_YAHOO:
        return INDEX_YAHOO[s]
    if s.startswith("^") or s.endswith(".BO"):
        return s
    return s + ".NS"


# ---------------------------------------------------------------- Yahoo

def _ttl(intraday):
    now = core.now_ist()
    phase, _ = core.market_phase(now)
    if phase == "open":
        return 45 if intraday else 300
    # for an hour after 15:30 the official close is still settling in: refresh soon, so a
    # last-minute price is not kept as the day's close
    if core.is_trading_day(now.date()) and core.CLOSE <= now.time() < datetime.time(16, 30):
        return 120 if intraday else 300
    return 900 if intraday else 3600


def chart(sym, interval="1d", rng="2y", ttl=None):
    """(meta, [Bar]) from Yahoo's chart endpoint. Bars with no close are dropped."""
    y = ysym(sym)
    path = "/v8/finance/chart/" + urllib.parse.quote(y, safe="")
    params = {"interval": interval, "range": rng, "includePrePost": "false", "events": "div,splits"}
    ttl = _ttl(interval != "1d") if ttl is None else ttl
    data, err = None, None
    for host in ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com"):
        try:
            data = core.get_json(host + path, params=params, ttl=ttl)
            break
        except urllib.error.HTTPError as e:
            err = e
            if e.code == 404:
                raise NSEError("Yahoo has no data for %s (%s): check the NSE symbol" % (sym, y))
        except NSEError as e:
            err = e
    if data is None:
        raise NSEError("could not reach Yahoo for %s: %s" % (sym, err))
    ch = data.get("chart") or {}
    if ch.get("error"):
        raise NSEError("Yahoo: %s: %s" % (y, ch["error"].get("description")))
    res = (ch.get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise NSEError("Yahoo returned no bars for %s" % y)
    q = res["indicators"]["quote"][0]
    bars = []
    for i, ts in enumerate(res["timestamp"]):
        c = q["close"][i]
        if c is None:
            continue
        o, h, l = q["open"][i], q["high"][i], q["low"][i]
        o = c if o is None else o
        h = max(c, o) if h is None else h
        l = min(c, o) if l is None else l
        bars.append(Bar(core.from_ts(ts), round(o, 2), round(h, 2), round(l, 2), round(c, 2),
                        q["volume"][i] or 0))
    return res.get("meta", {}), bars


def spark_quotes(symbols):
    """Latest quote for many symbols at once (Yahoo allows 20 per call):
    {symbol: {price, prev_close, chg_pct, high, low, volume, time}}."""
    syms = [clean_symbol(s) for s in symbols]
    batches = [syms[i:i + 20] for i in range(0, len(syms), 20)]

    def one(batch):
        ys = {ysym(s): s for s in batch}
        d = core.get_json("https://query2.finance.yahoo.com/v7/finance/spark",
                          params={"symbols": ",".join(ys), "range": "1d", "interval": "5m"},
                          ttl=_ttl(True))
        out = {}
        for r in (d.get("spark") or {}).get("result") or []:
            m = ((r.get("response") or [{}])[0] or {}).get("meta") or {}
            s = ys.get(r.get("symbol"))
            p, pc = m.get("regularMarketPrice"), m.get("previousClose") or m.get("chartPreviousClose")
            if s and p:
                out[s] = {"price": p, "prev_close": pc, "chg_pct": (p / pc - 1) * 100 if pc else None,
                          "high": m.get("regularMarketDayHigh"), "low": m.get("regularMarketDayLow"),
                          "volume": m.get("regularMarketVolume"),
                          "time": core.from_ts(m["regularMarketTime"]) if m.get("regularMarketTime") else None}
        return out
    res, _ = many(one, [tuple(b) for b in batches], workers=6)
    out = {}
    for v in res.values():
        out.update(v)
    return out


def announcements_all(from_day, to_day):
    """Every company's NSE filings in a date range: [{symbol, time, subject, text, link}]."""
    rows = nse_api("corporate-announcements", {"index": "equities", "from_date": from_day.strftime("%d-%m-%Y"),
                                               "to_date": to_day.strftime("%d-%m-%Y")}, ttl=120)
    out = []
    for r in rows or []:
        try:
            t = datetime.datetime.strptime(r.get("an_dt", ""), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except ValueError:
            continue
        out.append({"symbol": (r.get("symbol") or "").upper(), "time": t, "subject": r.get("desc", ""),
                    "text": (r.get("attchmntText") or "").strip(), "link": r.get("attchmntFile", "")})
    return out


def daily(sym, rng="2y", patch=True, ttl=None):
    """Daily bars. The last one is today's bar and is partial while the market is open.
    Yahoo's daily series sometimes lags a session behind its own quote; with patch=True
    the missing session is filled from the exchange's official file (or Yahoo's quote)."""
    meta, bars = chart(sym, "1d", rng, ttl=ttl)
    by_day = collections.OrderedDict()
    for b in bars:
        by_day[b.t.date()] = b._replace(t=datetime.datetime.combine(b.t.date(), core.OPEN, IST))
    out = list(by_day.values())
    if patch and out and meta.get("regularMarketTime"):
        md = core.from_ts(meta["regularMarketTime"]).date()
        if md > out[-1].t.date() and core.is_trading_day(md):
            got = _official_bar(sym, md, meta)
            if got:
                out.append(got[0])
                meta = dict(meta, patched_day=md.isoformat(), patched_from=got[1])
    return meta, out


INDEX_NAMES = {"^NSEI": "Nifty 50", "^NSEBANK": "Nifty Bank", "^CNXIT": "Nifty IT"}


def index_close(day):
    """NSE's official index closing file: {index name: (o, h, l, c, volume)}."""
    url = "%s/content/indices/ind_close_all_%s.csv" % (NSE_ARCHIVE, day.strftime("%d%m%Y"))
    try:
        body = core.http_get(url, ttl=-1 if day < core.today_ist() else 1800, retries=2)
    except urllib.error.HTTPError:
        return None
    out = {}
    for r in _csv_rows(body)[1:]:
        try:
            out[r[0]] = (float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[8] or 0))
        except (ValueError, IndexError):
            continue
    return out


def _official_bar(sym, day, meta):
    """(bar, source) for one session: from NSE / BSE official files, else from Yahoo's own quote.
    The source matters: only an exchange file counts as checked against the exchange."""
    t = datetime.datetime.combine(day, core.OPEN, IST)
    y = ysym(sym)
    try:
        if y in INDEX_NAMES:
            ic = index_close(day) or {}
            v = ic.get(INDEX_NAMES[y])
            if v:
                return Bar(t, v[0], v[1], v[2], v[3], v[4]), "NSE index file"
        elif y.endswith(".BO"):
            bb = bse_bhav(day) or {}
            v = bb.get(y[:-3])
            if v:
                return Bar(t, v["open"], v["high"], v["low"], v["close"], v["volume"]), "BSE bhavcopy"
        elif y.endswith(".NS"):
            bh = bhav_full(day) or {}
            v = bh.get(y[:-3])
            if v and v["close"]:
                return Bar(t, v["open"], v["high"], v["low"], v["close"], v["volume"] or 0), "NSE bhavcopy"
    except Exception:
        pass
    px, hi, lo = meta.get("regularMarketPrice"), meta.get("regularMarketDayHigh"), meta.get("regularMarketDayLow")
    if not (px and hi and lo):
        return None
    try:
        _, ib = chart(sym, "5m", "1d")
        o = next((b.o for b in ib if b.t.date() == day), px)
    except NSEError:
        o = px
    return Bar(t, o, max(hi, o, px), min(lo, o, px), px, meta.get("regularMarketVolume") or 0), "Yahoo quote"


def intraday(sym, rng="60d", interval="5m"):
    """(meta, OrderedDict date -> [Bar]) of regular-session bars, 09:15 to the 15:10 bar."""
    meta, bars = chart(sym, interval, rng)
    sessions = collections.OrderedDict()
    for b in bars:
        t = b.t.time()
        if t < core.OPEN or t > core.LAST_RELIABLE_BAR:
            continue
        sessions.setdefault(b.t.date(), []).append(b)
    return meta, sessions


def bar_minutes(interval):
    return int(interval.rstrip("m"))


def complete_bars(bars, now, minutes=5):
    """Only bars that have finished forming by `now`."""
    step = datetime.timedelta(minutes=minutes)
    return [b for b in bars if b.t + step <= now]


def many(func, items, workers=8):
    """Run func(item) in a small thread pool. Returns (results, errors) dicts."""
    out, errs = {}, {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(func, it): it for it in items}
        for f in concurrent.futures.as_completed(futs):
            it = futs[f]
            try:
                out[it] = f.result()
            except Exception as e:  # one bad symbol must not stop a scan
                errs[it] = str(e)
    return out, errs


# ---------------------------------------------------------------- NSE archives

def _forget(url):
    """Remove a cached answer that turned out not to be the file asked for."""
    try:
        os.remove(core._cache_file(url))
    except OSError:
        pass


def _csv_rows(body):
    text = body.decode("utf-8-sig", "replace")
    rdr = csv.reader(io.StringIO(text))
    rows = [[c.strip() for c in r] for r in rdr if r]
    return rows


def index_members(name):
    """[{symbol, company, industry}] for a Nifty index, or the F&O stock list."""
    name = name.lower().replace(" ", "").replace("-", "")
    if name == "fno":
        return [{"symbol": s, "company": "", "industry": ""} for s in sorted(fno_symbols())]
    if name not in INDEX_FILES:
        raise NSEError("unknown index %r. Use one of: %s, fno" % (name, ", ".join(INDEX_FILES)))
    body = core.http_get("%s/content/indices/%s.csv" % (NSE_ARCHIVE, INDEX_FILES[name]), ttl=86400)
    rows = _csv_rows(body)
    head = [h.lower() for h in rows[0]]
    i_sym, i_co, i_ind = head.index("symbol"), head.index("company name"), head.index("industry")
    return [{"symbol": r[i_sym], "company": r[i_co], "industry": r[i_ind]} for r in rows[1:] if len(r) > i_sym]


def fno_symbols():
    body = core.http_get(NSE_ARCHIVE + "/content/fo/fo_mktlots.csv", ttl=86400)
    out = set()
    for r in _csv_rows(body)[1:]:
        if len(r) > 1 and r[1] and r[1].upper() != "SYMBOL" and r[1] not in INDEX_UNDERLYINGS:
            out.add(r[1].upper())
    return out


def equity_list():
    """{symbol: {name, series, isin, listed}} for every NSE-listed equity."""
    body = core.http_get(NSE_ARCHIVE + "/content/equities/EQUITY_L.csv", ttl=86400)
    rows = _csv_rows(body)
    out = {}
    for r in rows[1:]:
        if len(r) >= 7:
            out[r[0].upper()] = {"name": r[1], "series": r[2], "listed": r[3], "isin": r[6]}
    return out


def sec_bands():
    """{symbol: {series, band}} from NSE's security-wise price band file.
    band is a percent (2, 5, 10, 20) or None for 'No Band' (F&O stocks)."""
    body = core.http_get(NSE_ARCHIVE + "/content/equities/sec_list.csv", ttl=6 * 3600)
    out = {}
    for r in _csv_rows(body)[1:]:
        if len(r) < 4:
            continue
        sym, series, band = r[0].upper(), r[1].upper(), r[3]
        try:
            b = float(band)
        except ValueError:
            b = None
        prev = out.get(sym)
        if prev is None or series == "EQ":
            out[sym] = {"series": series, "band": b, "band_text": band}
    return out


def company_name(sym):
    try:
        info = equity_list().get(clean_symbol(sym))
        return info["name"] if info else ""
    except Exception:
        return ""


def bhav_full(day):
    """NSE's full bhavcopy with delivery data for one day: {symbol: {...}} (EQ/BE series).
    None when NSE has no file (holiday, or not published yet: usually ~18:00 IST)."""
    url = "%s/products/content/sec_bhavdata_full_%s.csv" % (NSE_ARCHIVE, day.strftime("%d%m%Y"))
    try:
        body = core.http_get(url, ttl=-1 if day < core.today_ist() else 1800, retries=2)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise
    rows = _csv_rows(body)
    if not rows or "SYMBOL" not in rows[0][0].upper():
        _forget(url)
        return None
    head = [h.strip().upper() for h in rows[0]]
    ix = {h: i for i, h in enumerate(head)}
    out = {}

    def f(r, k):
        try:
            return float(r[ix[k]])
        except (ValueError, KeyError, IndexError):
            return None
    for r in rows[1:]:
        series = r[ix["SERIES"]].upper()
        if series not in ("EQ", "BE", "BZ", "SM", "ST"):
            continue
        sym = r[ix["SYMBOL"]].upper()
        if sym in out and series != "EQ":
            continue
        out[sym] = {
            "series": series, "prev_close": f(r, "PREV_CLOSE"), "open": f(r, "OPEN_PRICE"),
            "high": f(r, "HIGH_PRICE"), "low": f(r, "LOW_PRICE"), "last": f(r, "LAST_PRICE"),
            "close": f(r, "CLOSE_PRICE"), "vwap": f(r, "AVG_PRICE"), "volume": f(r, "TTL_TRD_QNTY"),
            "turnover_lacs": f(r, "TURNOVER_LACS"), "trades": f(r, "NO_OF_TRADES"),
            "deliv_qty": f(r, "DELIV_QTY"), "deliv_pct": f(r, "DELIV_PER"),
        }
    return out


def bse_bhav(day):
    """BSE's official bhavcopy for one day: {ticker: {code, isin, name, group, open, high, low,
    close, prev_close, volume}}. None when BSE has no file for that day."""
    url = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_%s_F_0000.CSV" % \
        day.strftime("%Y%m%d")
    try:
        body = core.http_get(url, headers={"Referer": "https://www.bseindia.com/"},
                             ttl=-1 if day < core.today_ist() else 1800, retries=2)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise
    text = body.decode("utf-8-sig", "replace")
    if not text.startswith("TradDt"):
        # BSE answers an unpublished day with its home page (HTTP 200): drop that from the
        # cache, or a past day's file would stay "missing" for ever
        _forget(url)
        return None
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        try:
            out[r["TckrSymb"].strip().upper()] = {
                "code": r["FinInstrmId"].strip(), "isin": r["ISIN"].strip(), "name": r["FinInstrmNm"].strip(),
                "group": r["SctySrs"].strip(), "open": float(r["OpnPric"]), "high": float(r["HghPric"]),
                "low": float(r["LwPric"]), "close": float(r["ClsPric"]), "prev_close": float(r["PrvsClsgPric"]),
                "volume": float(r["TtlTradgVol"] or 0)}
        except (KeyError, ValueError):
            continue
    return out


def latest_bse_bhav(on_or_before=None, max_back=8):
    d = on_or_before or core.today_ist()
    for _ in range(max_back):
        if core.is_trading_day(d):
            b = bse_bhav(d)
            if b:
                return d, b
        d -= datetime.timedelta(days=1)
    return None, None


# BSE groups where every trade must be delivered (no intraday)
BSE_T2T_GROUPS = {"T", "XT", "MT", "TS", "Z", "ZP"}


def symbol_master():
    """Every NSE and BSE equity, merged by ISIN: [{s, n, ex, bse}]. `s` is the NSE
    symbol, or TICKER.BO for BSE-only stocks. Cached for a day."""
    path = os.path.join(core.CACHE, "symbols-%s.json" % core.today_ist().isoformat())
    cached = core.read_json(path)
    if cached:
        return cached
    nse = equity_list()
    by_isin = {v["isin"]: k for k, v in nse.items()}
    out = {k: {"s": k, "n": v["name"], "ex": "NSE", "bse": ""} for k, v in nse.items()}
    _, bse = latest_bse_bhav()
    for tck, v in (bse or {}).items():
        sym = by_isin.get(v["isin"])
        if sym:
            out[sym]["ex"] = "NSE+BSE"
            out[sym]["bse"] = v["code"]
        elif v["isin"].startswith("INE") and v["isin"][7:9] == "01":
            # company equity only: INF = funds / ETFs, other INE types are bonds and NCDs
            out[tck + ".BO"] = {"s": tck + ".BO", "n": v["name"].title(), "ex": "BSE", "bse": v["code"]}
    rows = sorted(out.values(), key=lambda r: r["s"])
    core.write_json(path, rows)
    return rows


def latest_bhav(on_or_before=None, max_back=8):
    """(day, data) of the newest published bhavcopy on or before the given day."""
    d = on_or_before or core.today_ist()
    for _ in range(max_back):
        if core.is_trading_day(d):
            data = bhav_full(d)
            if data:
                return d, data
        d -= datetime.timedelta(days=1)
    return None, None


# ---------------------------------------------------------------- NSE API

def nse_api(path, params=None, ttl=600):
    try:
        return core.get_json(NSE_API + path, params=params, ttl=ttl, retries=2,
                             headers={"Referer": "https://www.nseindia.com/",
                                      "Accept": "application/json, text/plain, */*"})
    except urllib.error.HTTPError as e:
        raise NSEError("NSE website refused %s (HTTP %s). Try again in a minute." % (path, e.code))


def events(from_day=None, to_day=None):
    """Upcoming board meetings (results, dividends...) for all companies:
    [{symbol, company, purpose, desc, date}]."""
    from_day = from_day or core.today_ist()
    to_day = to_day or from_day + datetime.timedelta(days=14)
    rows = nse_api("event-calendar", {"index": "equities", "from_date": from_day.strftime("%d-%m-%Y"),
                                      "to_date": to_day.strftime("%d-%m-%Y")}, ttl=6 * 3600)
    out = []
    for r in rows or []:
        try:
            d = datetime.datetime.strptime(r["date"], "%d-%b-%Y").date()
        except (KeyError, ValueError):
            continue
        out.append({"symbol": r.get("symbol", "").upper(), "company": r.get("company", ""),
                    "purpose": r.get("purpose", ""), "desc": r.get("bm_desc", ""), "date": d})
    return out


def events_for(sym, days=14):
    sym = clean_symbol(sym)
    try:
        return [e for e in events(core.today_ist() - datetime.timedelta(days=1),
                                  core.today_ist() + datetime.timedelta(days=days))
                if e["symbol"] == sym]
    except NSEError:
        return None


def announcements(sym, from_day, to_day):
    rows = nse_api("corporate-announcements", {
        "index": "equities", "symbol": clean_symbol(sym),
        "from_date": from_day.strftime("%d-%m-%Y"), "to_date": to_day.strftime("%d-%m-%Y")}, ttl=300)
    out = []
    for r in rows or []:
        try:
            t = datetime.datetime.strptime(r.get("an_dt", ""), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except ValueError:
            continue
        out.append({"time": t, "subject": r.get("desc", ""), "text": (r.get("attchmntText") or "").strip(),
                    "link": r.get("attchmntFile", "")})
    return out


# ---------------------------------------------------------------- news

def google_news(query, hours=24):
    days = max(1, int((hours + 23) // 24))
    q = "%s when:%dd" % (query, days)
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    body = core.http_get(url, ttl=300)
    root = ET.fromstring(body)
    cutoff = core.now_ist() - datetime.timedelta(hours=hours)
    out, seen = [], set()
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        try:
            t = email.utils.parsedate_to_datetime(it.findtext("pubDate")).astimezone(IST)
        except (TypeError, ValueError):
            continue
        key = title.lower()[:80]
        if t < cutoff or key in seen:
            continue
        seen.add(key)
        out.append({"time": t, "title": title, "source": src, "link": it.findtext("link") or ""})
    out.sort(key=lambda x: x["time"], reverse=True)
    return out


def news_query(sym):
    name = company_name(sym)
    name = re.sub(r"\b(limited|ltd\.?|the)\b", "", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" .,")
    return '"%s"' % name if name else '"%s" NSE' % clean_symbol(sym)


# ---------------------------------------------------------------- fundamentals

FUND_TYPES = ["TotalRevenue", "NetIncome", "DilutedEPS", "OperatingIncome", "EBITDA"]


def fundamentals(sym):
    """{'quarterly': {type: [(date, value)]}, 'annual': {...}} from Yahoo. Yahoo's
    Indian fundamentals can skip quarters; callers must not assume continuity."""
    y = ysym(sym)
    types = ",".join(p + t for p in ("quarterly", "annual") for t in FUND_TYPES)
    # up to the start of today, so the URL (and its day-long cache) is the same all day
    now = int(datetime.datetime.combine(core.now_ist().date(), datetime.time(0), IST).timestamp())
    url = "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/" + \
        urllib.parse.quote(y, safe="")
    d = core.get_json(url, params={"type": types, "period1": now - 5 * 366 * 86400, "period2": now},
                      ttl=86400)
    out = {"quarterly": {}, "annual": {}}
    for res in (d.get("timeseries") or {}).get("result") or []:
        typ = (res.get("meta", {}).get("type") or [""])[0]
        for prefix in ("quarterly", "annual"):
            if typ.startswith(prefix):
                key = typ[len(prefix):]
                pts = []
                for p in res.get(typ) or []:
                    if p and p.get("reportedValue"):
                        pts.append((p["asOfDate"], p["reportedValue"]["raw"]))
                out[prefix][key] = sorted(pts)
    return out
