"""Local web app: `python -m nse web` serves http://localhost:8005 on this PC only.

The page calls the same engine as the CLI (research, radar, news), so the browser
and the terminal always show the same numbers. An online link is possible through a
Cloudflare tunnel on this PC (`cloudflared tunnel --url http://localhost:8005`); it
opens only after web_password is set in trader/config.json, and asks for it.
On a cloud server (Render): `python -m nse web --host 0.0.0.0 --port $PORT --no-browser`
with WEB_PASSWORD set; every visitor then needs the password."""

import base64
import hmac
import json
import os
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import core, data, radar, research

UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webui")
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}

_memo = {}
_memo_lock = threading.Lock()


def memo(key, ttl, fn):
    """Small in-memory cache so repeated clicks do not re-run a long scan."""
    with _memo_lock:
        hit = _memo.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _memo_lock:
        _memo[key] = (time.time(), val)
    return val


def _clean(o):
    """JSON has no NaN or Infinity: turn them into null."""
    if isinstance(o, float):
        return o if o == o and o not in (float("inf"), float("-inf")) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


def _num(q, k, default, lo, hi):
    """A number from the query string, refused unless lo <= x <= hi (NaN and inf never pass)."""
    try:
        x = float(q.get(k, [default])[0])
    except (TypeError, ValueError):
        raise core.NSEError("%s must be a number" % k)
    if not lo <= x <= hi:
        raise core.NSEError("%s must be between %s and %s" % (k, "{:,.0f}".format(lo), "{:,.0f}".format(hi)))
    return x


def _amount(q):
    return _num(q, "amount", 10000, 1, 1e9)     # up to Rs 100 crore


def api_status(q):
    now = core.now_ist()
    phase, note = core.market_phase(now)
    cfg = core.load_config()
    up = sorted((d, n) for d, n in core.holidays().items() if d >= now.date().isoformat())[:3]
    return {"phase": phase, "note": note, "now": now.strftime("%a %d %b %Y, %H:%M IST"),
            "holidays": [{"date": d, "name": n} for d, n in up],
            "capital": cfg["capital"], "risk_per_trade": cfg["risk_per_trade"]}


def api_symbols(q):
    return memo("symbols", 6 * 3600, data.symbol_master)


def api_research(q):
    sym = q.get("s", [""])[0]
    r = research.compute(sym, amount=_amount(q))
    prof = r.pop("_prof", None)
    r["radar"] = None
    if prof:
        sc, why = RADAR.score_for(r["symbol"], prof, r["price"]["last"], r["price"]["change_pct"])
        r["radar"] = {"score": sc, "why": why}
    return r


def api_intraday(q):
    return research.intraday(q.get("s", [""])[0], amount=_amount(q))


def api_news(q):
    return research.news(q.get("s", [""])[0], hours=int(_num(q, "hours", 48, 1, 720)))


def api_quotes(q):
    """Live quotes for the ticker tape: ?s=NIFTY,BANKNIFTY,TCS"""
    syms = [s for s in q.get("s", [""])[0].split(",") if s.strip()][:40]
    out = data.spark_quotes(syms)
    return {s: {"price": v["price"], "chg_pct": v["chg_pct"], "time": v["time"].strftime("%H:%M:%S") if v["time"] else None}
            for s, v in out.items()}


RADAR = radar.Radar("nifty500")


def api_radar(q):
    return RADAR.view(_amount(q), core.load_config())


def api_radar_refresh(q):
    RADAR.refresh()
    return {"ok": True}


ROUTES = {"/api/quotes": api_quotes, "/api/radar": api_radar, "/api/radar/refresh": api_radar_refresh,
          "/api/status": api_status, "/api/symbols": api_symbols, "/api/research": api_research,
          "/api/intraday": api_intraday, "/api/news": api_news}


# The page may load only its own files, plus Google's font files; no other site may frame it.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

TUNNEL = ".trycloudflare.com"   # Cloudflare's free quick-tunnel names
_fail_lock = threading.Lock()    # wrong passwords wait their turn: one guess per second at most


class Handler(BaseHTTPRequestHandler):
    server_version = "Munimji"
    sys_version = ""

    def log_message(self, fmt, *args):
        line = str(args[0]) if args else ""
        if not any(k in line for k in ("/api/quote", "/api/radar", "/api/status")):
            print("  %s  %s" % (time.strftime("%H:%M:%S"), fmt % args))

    def _send(self, code, body, ctype, extra=()):
        self.send_response(code)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(_clean(obj), default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _password_ok(self, pw):
        kind, _, token = self.headers.get("Authorization", "").partition(" ")
        try:
            given = base64.b64decode(token, validate=True).decode("utf-8").partition(":")[2]
        except ValueError:      # bad base64 and bad UTF-8 are both ValueErrors
            given = None
        ok = kind.lower() == "basic" and given is not None and hmac.compare_digest(given.encode(), pw.encode())
        if not ok and token:
            with _fail_lock:
                time.sleep(1)
        return ok

    def _gate(self, path):
        """None if the request may go on, else (code, message).
        This computer: open, as before. The online link: only under the tunnel's https name
        (or a name in web_hosts), and only with web_password."""
        port = self.server.server_address[1]
        host = self.headers.get("Host", "").lower()
        # Cloudflare stamps every request that came through the tunnel with Cf-Connecting-Ip
        # on a cloud server nobody is "this computer": anyone can type localhost in the Host header
        if (getattr(self.server, "local_only", True) and host in ("127.0.0.1:%d" % port, "localhost:%d" % port)
                and "Cf-Connecting-Ip" not in self.headers):
            own = ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)
        else:
            cfg = core.load_config()
            names = [str(h).lower() for h in cfg.get("web_hosts") or []]
            if not (host.endswith(TUNNEL) or host in names):
                return 403, "forbidden"      # a web page that points its own name at this PC (DNS rebinding)
            pw = str(cfg.get("web_password") or "")
            if len(pw) < 8:
                return 403, "Online access is off. Put a web_password (8+ characters) in trader/config.json."
            if self.headers.get("X-Forwarded-Proto", "https") != "https":
                return 403, "Use the https:// link."
            if not self._password_ok(pw):
                return 401, "Password needed."
            own = ("https://" + host,)
        # browsers say where a request comes from; another website's page must not call the API
        site, origin = self.headers.get("Sec-Fetch-Site"), self.headers.get("Origin")
        if path.startswith("/api/") and not ((not site or site in ("same-origin", "none")) and
                                             (not origin or origin in own)):
            return 403, "forbidden"
        return None

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        refused = self._gate(u.path)
        if refused:
            code, msg = refused
            ask = [("WWW-Authenticate", 'Basic realm="Munimji", charset="UTF-8"')] if code == 401 else ()
            self._send(code, msg.encode("utf-8"), "text/plain; charset=utf-8", ask)
            return
        if u.path in ROUTES:
            try:
                self._json(200, ROUTES[u.path](urllib.parse.parse_qs(u.query)))
            except core.NSEError as e:
                self._json(400, {"error": str(e)})
            except Exception as e:
                traceback.print_exc()
                self._json(500, {"error": "%s: %s" % (type(e).__name__, e)})
            return
        name = "index.html" if u.path in ("/", "/index.html") else u.path.lstrip("/")
        path = os.path.normpath(os.path.join(UI, name))
        if not path.startswith(UI + os.sep) or not os.path.isfile(path):
            self._send(404, b"not found", "text/plain")
            return
        with open(path, "rb") as fh:
            self._send(200, fh.read(), TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))


class Server(ThreadingHTTPServer):
    # Python turns on SO_REUSEADDR here. On Windows that lets a second copy of the app bind a
    # port that is already in use, so the browser could reach the old copy; elsewhere it is needed.
    allow_reuse_address = os.name != "nt"
    local_only = True


LOCAL = ("127.0.0.1", "localhost")


def make_server(port, host="127.0.0.1"):
    """127.0.0.1 (default): the app is reachable from this computer, not from the network.
    The online link reaches it through cloudflared, which also runs on this computer.
    Any other host (0.0.0.0 on a cloud server) is open to the network, so every request
    needs the password."""
    srv = Server((host, port), Handler)
    srv.local_only = host in LOCAL
    return srv


def run(args):
    core.ensure_dirs()
    host = getattr(args, "host", "127.0.0.1")
    cloud = host not in LOCAL
    has_pw = len(str(core.load_config().get("web_password") or "")) >= 8
    if cloud and not has_pw:
        raise core.NSEError("--host %s opens the app to the network: set WEB_PASSWORD "
                            "(8+ characters) first" % host)
    httpd = None
    tries = 1 if cloud else 10      # a cloud server gives one port; it must be that one
    for port in range(args.port, args.port + tries):
        try:
            httpd = make_server(port, host)
            break
        except OSError:
            continue
    if httpd is None:
        raise core.NSEError("ports %d-%d are busy" % (args.port, args.port + tries - 1))
    url = "http://localhost:%d" % httpd.server_address[1]
    print("NSE Trader web app: %s   (Ctrl+C to stop)" % url, flush=True)
    if cloud:
        print("Cloud mode on %s: every visitor needs the password." % host)
    elif has_pw:
        print("Online link: allowed with password. Start it with: cloudflared tunnel --url %s" % url)
    else:
        print("Online link: off. To allow it, set web_password in trader\\config.json")
    print("Loading the NSE + BSE stock list in the background...")
    threading.Thread(target=lambda: memo("symbols", 6 * 3600, data.symbol_master), daemon=True).start()
    threading.Thread(target=core.prune_cache, daemon=True).start()
    print("Radar (Top 5) starting: first ranking takes about 30 seconds, then every 2 minutes in market hours.")
    RADAR.start()
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
