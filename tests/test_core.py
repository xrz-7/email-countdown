from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import signing  # noqa: E402
from app.errors import BadRequest  # noqa: E402
from app.params import parse_render_request  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.timeutil import compute, parse_end  # noqa: E402


class SigningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.secret = "unit-test-secret-0123456789"
        self.params = {
            "e": "2026-12-01T15:00:00+08:00",
            "tpl": "bfcm",
            "w": "600",
            "h": "220",
        }

    def test_roundtrip(self) -> None:
        signature = signing.sign(self.secret, self.params)
        self.assertTrue(signing.verify(self.secret, self.params, signature))

    def test_tampered_deadline_is_rejected(self) -> None:
        signature = signing.sign(self.secret, self.params)
        changed = dict(self.params, e="2026-12-02T15:00:00+08:00")
        self.assertFalse(signing.verify(self.secret, changed, signature))

    def test_unknown_params_do_not_change_signature(self) -> None:
        signature = signing.sign(self.secret, self.params)
        self.assertEqual(signature, signing.sign(self.secret, dict(self.params, cb="9")))
        self.assertEqual(signature, signing.sign(self.secret, dict(self.params, zzz="1")))

    def test_order_does_not_matter(self) -> None:
        reversed_params = dict(reversed(list(self.params.items())))
        self.assertEqual(
            signing.sign(self.secret, self.params),
            signing.sign(self.secret, reversed_params),
        )

    def test_cache_buster_is_kept_in_url(self) -> None:
        url = signing.build_url_with_secret(
            self.secret,
            "https://img.example.com/",
            dict(self.params, cb="123", u="abc"),
            "png",
        )
        self.assertIn("/t/", url)
        self.assertTrue(url.endswith(".png?e=2026-12-01T15%3A00%3A00%2B08%3A00&h=220&tpl=bfcm&w=600&cb=123&u=abc"))


class TimeTests(unittest.TestCase):
    def test_parse_z_suffix(self) -> None:
        parsed = parse_end("2026-12-01T07:00:00Z")
        self.assertEqual(parsed.utcoffset(), timedelta(0))

    def test_parse_requires_offset(self) -> None:
        with self.assertRaises(BadRequest):
            parse_end("2026-12-01T15:00:00")

    def test_parse_rejects_garbage(self) -> None:
        with self.assertRaises(BadRequest):
            parse_end("tomorrow")

    def test_compute_splits_units(self) -> None:
        end = datetime(2026, 12, 1, 15, 0, tzinfo=timezone(timedelta(hours=8)))
        now = end - timedelta(days=1, hours=2, minutes=3, seconds=4)
        countdown = compute(end, now)
        self.assertEqual((countdown.days, countdown.hours), (1, 2))
        self.assertEqual((countdown.minutes, countdown.seconds), (3, 4))
        self.assertEqual(countdown.dd, "01")
        self.assertFalse(countdown.ended)

    def test_compute_clamps_after_deadline(self) -> None:
        end = datetime(2026, 12, 1, tzinfo=timezone.utc)
        countdown = compute(end, end + timedelta(hours=1))
        self.assertTrue(countdown.ended)
        self.assertEqual(countdown.total_seconds, 0)

    def test_end_local_includes_offset(self) -> None:
        end = datetime(2026, 12, 1, 15, 0, tzinfo=timezone(timedelta(hours=8)))
        countdown = compute(end, end - timedelta(hours=1))
        self.assertIn("Dec 1, 2026", countdown.end_local)
        self.assertIn("3:00 PM", countdown.end_local)
        self.assertIn("UTC+08:00", countdown.end_local)


class ParamsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings(secret="unit-test-secret-0123456789")
        self.templates = {"bfcm", "minimal"}
        self.base = {"e": "2026-12-01T15:00:00+08:00"}

    def test_defaults(self) -> None:
        request = parse_render_request(self.base, self.settings, self.templates)
        self.assertEqual(request.template, "bfcm")
        self.assertEqual((request.width, request.height), (600, 220))
        self.assertFalse(request.transparent)

    def test_bad_color(self) -> None:
        with self.assertRaises(BadRequest):
            parse_render_request(dict(self.base, bg="red"), self.settings, self.templates)

    def test_unknown_template(self) -> None:
        with self.assertRaises(BadRequest):
            parse_render_request(dict(self.base, tpl="nope"), self.settings, self.templates)

    def test_size_is_bounded(self) -> None:
        with self.assertRaises(BadRequest):
            parse_render_request(dict(self.base, w="99999"), self.settings, self.templates)

    def test_logo_requires_allowlist(self) -> None:
        with self.assertRaises(BadRequest):
            parse_render_request(
                dict(self.base, logo="https://cdn.example.com/a.png"),
                self.settings,
                self.templates,
            )

    def test_logo_allowlisted_host(self) -> None:
        settings = Settings(
            secret="unit-test-secret-0123456789",
            allowed_image_hosts=("example.com",),
        )
        request = parse_render_request(
            dict(self.base, logo="https://cdn.example.com/a.png"), settings, self.templates
        )
        self.assertEqual(request.logo, "https://cdn.example.com/a.png")

    def test_logo_rejects_http(self) -> None:
        settings = Settings(
            secret="unit-test-secret-0123456789",
            allowed_image_hosts=("example.com",),
        )
        with self.assertRaises(BadRequest):
            parse_render_request(
                dict(self.base, logo="http://example.com/a.png"), settings, self.templates
            )


if __name__ == "__main__":
    unittest.main()
