import io
import sys
import unittest
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import rotate_guest_password  # noqa: E402
import setup_guest_wlan  # noqa: E402

MODULES = (rotate_guest_password, setup_guest_wlan)

BAD_BASE_URLS = (
    "https://169.254.169.254",
    "https://evil.example.com",
    "https://api.mist.com.evil.example",
    "http://api.mist.com",
    "https://api.mist.com:8443",
    "https://user:pw@api.mist.com",
    "https://api.mist.com/other",
    "https://api.mist.com?x=1",
    "https://api.mist.com:notaport",
    "file:///etc/passwd",
)

BAD_PATHS = (
    "/orgs/../../admin",
    "/orgs/o@evil.example",
    "/orgs/o#frag",
    "/orgs/o\\x",
    "//evil.example/x",
    "orgs/o",
    "/orgs/o/%2e%2e",
)


class _FakeResponse:
    def read(self):
        return b"{}"

    def getcode(self):
        return 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class MistUrlGuardTests(unittest.TestCase):
    def test_rejects_non_mist_base_urls_without_network(self):
        for mod in MODULES:
            for base in BAD_BASE_URLS:
                with self.subTest(module=mod.__name__, base=base):
                    with mock.patch.object(mod._OPENER, "open") as opened:
                        with self.assertRaises(RuntimeError):
                            mod.mist_request("GET", base, "tok", "/orgs/o")
                    opened.assert_not_called()
                    self.assertIsNotNone(mod.mist_api_url_error(base))

    def test_rejects_unsafe_paths_without_network(self):
        for mod in MODULES:
            for path in BAD_PATHS:
                with self.subTest(module=mod.__name__, path=path):
                    with mock.patch.object(mod._OPENER, "open") as opened:
                        with self.assertRaises(RuntimeError):
                            mod.mist_request("GET", "https://api.mist.com", "tok", path)
                    opened.assert_not_called()

    def test_allowed_request_targets_the_mist_host(self):
        for mod in MODULES:
            with self.subTest(module=mod.__name__):
                with mock.patch.object(mod._OPENER, "open",
                                       return_value=_FakeResponse()) as opened:
                    mod.mist_request("GET", "https://api.eu.mist.com/", "tok",
                                     "/orgs/o-1/wlans?limit=1000&page=2")
                req = opened.call_args[0][0]
                self.assertEqual(
                    req.full_url,
                    "https://api.eu.mist.com/api/v1/orgs/o-1/wlans?limit=1000&page=2")

    def test_setup_rejects_unrecognized_cloud_before_request(self):
        with mock.patch.object(setup_guest_wlan, "mist_request") as req:
            ok, _msg = setup_guest_wlan.validate_credentials(
                "http://api.mist.com", "tok", "org")
        self.assertFalse(ok)
        req.assert_not_called()

    def test_rotate_config_rejects_insecure_url(self):
        env = REPO / "tests" / "_tmp_ssrf.env"
        env.write_text("MIST_API_URL=http://api.mist.com\nMIST_API_TOKEN=t\n"
                       "MIST_ORG_ID=o\nMIST_WLAN_ID=w\n")
        self.addCleanup(lambda: env.unlink(missing_ok=True))
        with self.assertRaises(SystemExit) as ctx:
            rotate_guest_password.load_config(env)
        self.assertEqual(ctx.exception.code, 1)


class RedirectTests(unittest.TestCase):
    def test_redirects_are_not_followed(self):
        for mod in MODULES:
            with self.subTest(module=mod.__name__):
                handler = next(h for h in mod._OPENER.handlers
                               if isinstance(h, urllib.request.HTTPRedirectHandler))
                req = urllib.request.Request("https://api.mist.com/api/v1/x")
                req.add_header("Authorization", "Token secret")
                headers = Message()
                headers["Location"] = "https://169.254.169.254/latest/meta-data"
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    mod._OPENER.error("https", req, io.BytesIO(b""), 302,
                                      "Found", headers)
                self.assertEqual(ctx.exception.code, 302)
                self.assertIsInstance(handler, mod._NoRedirect)


if __name__ == "__main__":
    unittest.main()
