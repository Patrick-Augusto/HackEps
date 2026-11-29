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


if __name__ == "__main__":
    unittest.main()
