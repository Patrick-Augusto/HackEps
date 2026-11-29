import importlib
import os
import unittest
from unittest import mock


class _Lazy(object):
    # dashboard.DB is bound at first import; test_unoq_dashboard sets HACKEPS_DB first, so import lazily.
    def __getattr__(self, name):
        return getattr(importlib.import_module("tools.unoq.dashboard"), name)


dashboard = _Lazy()


class LogsParamTest(unittest.TestCase):
    def n_for(self, qs):
        with mock.patch("tools.unoq.dashboard.journal", return_value=[]) as j:
            r = dashboard.dash.test_client().get("/?tab=logs" + qs)
        self.assertEqual(r.status_code, 200)
        return j.call_args[0][0]

    def test_clamp(self):
        self.assertEqual(self.n_for("&n=x"), 300)
        self.assertEqual(self.n_for(""), 300)
        self.assertEqual(self.n_for("&n=99999999"), 1000)
        self.assertEqual(self.n_for("&n=0"), 1)
        self.assertEqual(self.n_for("&n=-5"), 1)
        self.assertEqual(self.n_for("&n=50"), 50)


class TokenGateTest(unittest.TestCase):
    def test_open_without_env(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            self.assertEqual(dashboard.dash.test_client().get("/").status_code, 200)

    def test_gate(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": "s3cret"}):
            c = dashboard.dash.test_client()
            self.assertEqual(c.get("/").status_code, 401)
            self.assertEqual(c.get("/?token=wrong").status_code, 401)
            # ?token= no longer authenticates (deliberate: the URL lands in logs/history); it gets the login form
            r = c.get("/?tab=logs&token=s3cret")
            self.assertEqual(r.status_code, 401)
            self.assertIn('action="/silos/login"', r.get_data(as_text=True))
            self.assertNotIn("s3cret", r.get_data(as_text=True))
            self.assertNotIn("Set-Cookie", r.headers)
            r = c.post("/silos/login", data={"token": "s3cret", "tab": "logs"})  # POST login
            self.assertEqual((r.status_code, r.headers["Location"]), (303, "/?tab=logs"))
            self.assertNotIn("s3cret", r.get_data(as_text=True) + r.headers["Location"])
            self.assertIn("httponly", r.headers["Set-Cookie"].lower())
            self.assertIn("samesite=strict", r.headers["Set-Cookie"].lower())
            self.assertEqual(c.get("/?tab=logs").status_code, 200)  # cookie only
            self.assertEqual(dashboard.dash.test_client().get("/?tab=logs&token=s3cret").status_code, 401)
            self.assertEqual(dashboard.dash.test_client().get(
                "/", headers={"Authorization": "Bearer s3cret"}).status_code, 200)
            self.assertEqual(dashboard.dash.test_client().get(
                "/", headers={"Authorization": "Bearer nope"}).status_code, 401)


class LoginUsabilityTest(unittest.TestCase):
    """Real report: the token copied from `adb shell cat` came with a trailing space/\\r and the login said a bare
    "Forbidden". Surrounding whitespace is ignored and a wrong token shows the form again with a clear message."""

    def test_whitespace_around_the_token_is_ignored(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": "s3cret"}):
            for typed in ("s3cret ", " s3cret", "s3cret\r", "s3cret\r\n", "\ts3cret  "):
                r = dashboard.dash.test_client().post("/silos/login", data={"token": typed, "tab": "silos"})
                self.assertEqual(r.status_code, 303, repr(typed))
                self.assertIn("dash_token=s3cret;", r.headers["Set-Cookie"])

    def test_wrong_token_shows_the_form_with_a_message_and_no_echo(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_TOKEN": "s3cret"}):
            r = dashboard.dash.test_client().post("/silos/login", data={"token": "<b>typed-wrong</b>", "tab": "silos"})
            body = r.get_data(as_text=True)
            self.assertEqual(r.status_code, 403)
            self.assertIn("Token incorrecto", body)
            self.assertIn('action="/silos/login"', body)
            self.assertNotIn("typed-wrong", body)
            self.assertNotIn("s3cret", body)
            self.assertNotIn("Set-Cookie", r.headers)
            self.assertNotIn("Token incorrecto", dashboard.dash.test_client().get("/").get_data(as_text=True))


class LocalOnlyTest(unittest.TestCase):
    """Team request: no password when the panel is only reachable from the board (loopback + adb forward)."""

    def test_loopback_without_token_allows_writes(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "127.0.0.1"}):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            with mock.patch("tools.unoq.dashboard.prevision.verificar", return_value=[]) as v:
                r = dashboard.dash.test_client().post("/silos/verificar")
            self.assertEqual(r.status_code, 303)
            v.assert_called_once()

    def test_loopback_bind_but_remote_or_proxied_request_stays_closed(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "127.0.0.1"}):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            with mock.patch("tools.unoq.dashboard.prevision.verificar") as v:
                c = dashboard.dash.test_client()
                self.assertEqual(c.post("/silos/verificar", environ_base={"REMOTE_ADDR": "10.86.210.50"}).status_code, 403)
                self.assertEqual(c.post("/silos/verificar", headers={"X-Forwarded-For": "1.2.3.4"}).status_code, 403)
            v.assert_not_called()

    def test_lan_without_token_keeps_writes_closed(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "0.0.0.0"}):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            with mock.patch("tools.unoq.dashboard.prevision.verificar") as v:
                self.assertEqual(dashboard.dash.test_client().post("/silos/verificar").status_code, 403)
            v.assert_not_called()

    def test_browser_post_from_the_panel_is_same_origin(self):
        # "no-referrer" made browsers send Origin: null on the panel's own forms, so every write was a 403.
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "127.0.0.1"}):
            os.environ.pop("HACKEPS_DASH_TOKEN", None)
            c = dashboard.dash.test_client()
            self.assertIn('<meta name="referrer" content="same-origin">', c.get("/?tab=silos").get_data(as_text=True))
            with mock.patch("tools.unoq.dashboard.prevision.verificar", return_value=[]):
                self.assertEqual(c.post("/silos/verificar", headers={"Origin": "http://localhost"}).status_code, 303)
                self.assertEqual(c.post("/silos/verificar", headers={"Origin": "null"}).status_code, 403)

    def test_token_set_still_requires_it_even_on_loopback(self):
        with mock.patch.dict(os.environ, {"HACKEPS_DASH_HOST": "127.0.0.1", "HACKEPS_DASH_TOKEN": "s3cret"}):
            self.assertEqual(dashboard.dash.test_client().post("/silos/verificar").status_code, 403)


if __name__ == "__main__":
    unittest.main()
