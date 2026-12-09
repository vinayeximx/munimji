"""Web server safety: M1 (only this computer's own page may use the API), L4 (security
headers), L3 (bad numbers are refused cleanly), L1 (a second copy cannot share the port),
and the online link (Cloudflare tunnel) that opens only with web_password."""

import base64
import os
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

from support import Isolated
from nse import core, web

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Served(Isolated):
    NOW = "2026-10-24 12:00"

    def setUp(self):
        super().setUp()
        self.srv = web.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.port = self.srv.server_address[1]

    def get(self, path, headers=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), headers=headers or {})
        try:
            with OPENER.open(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, dict(e.headers), e.read()


class WebServer(Served):
    def test_own_page_and_api_work(self):
        self.assertEqual(self.get("/")[0], 200)
        self.assertEqual(self.get("/api/status", {"Sec-Fetch-Site": "same-origin"})[0], 200)
        self.assertEqual(self.get("/api/status", {"Host": "localhost:%d" % self.port})[0], 200)

    def test_foreign_host_is_refused(self):           # DNS rebinding
        for path in ("/", "/api/status"):
            self.assertEqual(self.get(path, {"Host": "attacker.example:%d" % self.port})[0], 403, path)

    def test_other_websites_cannot_call_the_api(self):
        self.assertEqual(self.get("/api/status", {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.get("/api/status", {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.get("/api/radar/refresh", {"Sec-Fetch-Site": "same-site"})[0], 403)

    def test_security_headers(self):
        _, h, _ = self.get("/")
        self.assertIn("frame-ancestors 'none'", h.get("Content-Security-Policy", ""))
        self.assertIn("script-src 'self'", h.get("Content-Security-Policy", ""))
        self.assertEqual(h.get("X-Frame-Options"), "DENY")
        self.assertEqual(h.get("Referrer-Policy"), "no-referrer")
        self.assertNotIn("Python", h.get("Server", ""))

    def test_bad_numbers_are_refused(self):
        for path in ("/api/radar?amount=nan", "/api/radar?amount=-5", "/api/research?s=TCS&amount=inf",
                     "/api/intraday?s=TCS&amount=0", "/api/news?s=TCS&hours=nan", "/api/news?s=TCS&hours=99999"):
            code, _, body = self.get(path)
            self.assertEqual(code, 400, path)
            self.assertNotIn(b"ValueError", body, path)

    def test_a_second_copy_cannot_take_the_same_port(self):
        with self.assertRaises(OSError):
            web.make_server(self.port)


class OnlineLink(Served):
    HOST = "odd-words-here.trycloudflare.com"
    PW = "test-pass-123"

    def remote(self, path, pw=None, host=None, **extra):
        h = {"Host": host or self.HOST, "Cf-Connecting-Ip": "203.0.113.9", "X-Forwarded-Proto": "https"}
        if pw is not None:
            h["Authorization"] = "Basic " + base64.b64encode(("munimji:" + pw).encode()).decode()
        h.update(extra)
        return self.get(path, h)

    def set_config(self, **kw):
        core.write_json(core.trader_path("config.json"), kw)

    def test_off_until_a_password_is_set(self):
        self.assertEqual(self.remote("/", "anything")[0], 403)
        self.set_config(web_password="short")
        self.assertEqual(self.remote("/", "short")[0], 403)

    def test_asks_for_the_password(self):
        self.set_config(web_password=self.PW)
        code, h, _ = self.remote("/")
        self.assertEqual(code, 401)
        self.assertIn("Basic", h.get("WWW-Authenticate", ""))
        self.assertEqual(self.remote("/", "wrong-pass-1")[0], 401)
        self.assertEqual(self.remote("/api/status", "%%%not-base64")[0], 401)

    def test_right_password_opens_page_and_api(self):
        self.set_config(web_password=self.PW)
        self.assertEqual(self.remote("/", self.PW)[0], 200)
        self.assertEqual(self.remote("/api/status", self.PW, Origin="https://" + self.HOST)[0], 200)

    def test_still_refused_even_with_the_password(self):
        self.set_config(web_password=self.PW)
        self.assertEqual(self.remote("/", self.PW, host="attacker.example")[0], 403)
        self.assertEqual(self.remote("/", self.PW, **{"X-Forwarded-Proto": "http"})[0], 403)
        self.assertEqual(self.remote("/api/status", self.PW, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.remote("/api/status", self.PW, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        # a tunnel request cannot pass as this computer by naming localhost
        self.assertEqual(self.remote("/", host="127.0.0.1:%d" % self.port)[0], 403)

    def test_own_domain_from_web_hosts(self):
        self.set_config(web_password=self.PW, web_hosts=["Munimji.in"])
        self.assertEqual(self.remote("/", self.PW, host="munimji.in")[0], 200)
        self.assertEqual(self.remote("/", self.PW, host="other.in")[0], 403)


class CloudServer(OnlineLink):
    """Render: bound to 0.0.0.0, so nobody counts as "this computer"; password from WEB_PASSWORD."""
    HOST = "munimji.onrender.com"

    def setUp(self):
        super().setUp()
        self.srv.local_only = False       # as make_server(port, "0.0.0.0") sets it, without opening the firewall
        env = mock.patch.dict(os.environ, {"WEB_PASSWORD": self.PW, "RENDER_EXTERNAL_HOSTNAME": self.HOST})
        env.start()
        self.addCleanup(env.stop)

    def remote(self, path, pw=None, host=None, **extra):
        h = {"Host": host or self.HOST, "X-Forwarded-Proto": "https"}
        if pw is not None:
            h["Authorization"] = "Basic " + base64.b64encode(("munimji:" + pw).encode()).decode()
        h.update(extra)
        return self.get(path, h)

    def set_config(self, **kw):           # the environment wins over the file on a cloud server
        pass

    def test_off_until_a_password_is_set(self):
        with mock.patch.dict(os.environ, {"WEB_PASSWORD": ""}):
            self.assertEqual(self.remote("/", "anything")[0], 403)

    def test_own_domain_from_web_hosts(self):
        with mock.patch.dict(os.environ, {"WEB_HOSTS": "Munimji.in"}):
            self.assertEqual(self.remote("/", self.PW, host="munimji.in")[0], 200)
        self.assertEqual(self.remote("/", self.PW, host="other.in")[0], 403)

    def test_localhost_name_does_not_skip_the_password(self):
        for host in ("localhost:%d" % self.port, "127.0.0.1:%d" % self.port):
            self.assertEqual(self.remote("/", host=host)[0], 403, host)
            self.assertEqual(self.remote("/api/status", self.PW, host=host)[0], 403, host)

    def test_make_server_marks_the_network_host(self):
        self.assertTrue(self.srv.__class__.local_only)
        self.assertEqual(web.LOCAL, ("127.0.0.1", "localhost"))

    def test_run_refuses_network_host_without_password(self):
        args = mock.Mock(host="0.0.0.0", port=0, no_browser=True)
        with mock.patch.dict(os.environ, {"WEB_PASSWORD": ""}), mock.patch.object(web, "make_server") as ms:
            with self.assertRaises(core.NSEError):
                web.run(args)
            ms.assert_not_called()


if __name__ == "__main__":
    unittest.main()
