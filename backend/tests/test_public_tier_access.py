"""Unit tests for 3-tier access control (public / authenticated / owner) and anonymous rate limiting."""
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from app.api.auth import _enforce_general_user_route
from app.api.ui_policies import PUBLIC_FEATURES, _permitted_for_account
from app.services.public_rate_limit import enforce_public_rate_limit, reset_public_rate_limiter


def _make_request(path: str, client_ip: str = "203.0.113.10") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [(b"x-forwarded-for", client_ip.encode("ascii"))],
        "client": (client_ip, 12345),
    }
    return Request(scope)


class PublicTierAccessTests(unittest.TestCase):
    def setUp(self):
        reset_public_rate_limiter()

    def tearDown(self):
        reset_public_rate_limiter()

    def test_anonymous_guest_only_gets_enabled_all_public_features(self):
        for key in PUBLIC_FEATURES:
            self.assertTrue(_permitted_for_account(key, None, "enabled", "all"))
            self.assertFalse(_permitted_for_account(key, None, "beta", "owner"))
            self.assertFalse(_permitted_for_account(key, None, "enabled", "owner"))
            self.assertFalse(_permitted_for_account(key, None, "hidden", "all"))

        for personal_or_admin in ("today", "tasks", "notes", "drive", "life_inbox", "line", "integrations"):
            self.assertFalse(_permitted_for_account(personal_or_admin, None, "enabled", "all"))

    def test_general_user_route_allows_map_reads_and_blocks_backfill(self):
        general = {"sub": "u-general", "email": "general@example.org"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            _enforce_general_user_route(_make_request("/api/v1/map/config"), general)
            _enforce_general_user_route(_make_request("/api/v1/map/items"), general)
            with self.assertRaises(HTTPException) as ctx:
                _enforce_general_user_route(_make_request("/api/v1/map/geocode:backfill"), general)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_public_rate_limiter_enforces_429_per_ip(self):
        req_a = _make_request("/api/v1/free-events/curated", "198.51.100.1")
        req_b = _make_request("/api/v1/free-events/curated", "198.51.100.2")
        with patch.dict(os.environ, {"PUBLIC_API_RATE_LIMIT_PER_MIN": "3"}):
            for _ in range(3):
                enforce_public_rate_limit(req_a, bucket_name="test")
            with self.assertRaises(HTTPException) as ctx:
                enforce_public_rate_limit(req_a, bucket_name="test")
            self.assertEqual(ctx.exception.status_code, 429)
            self.assertIn("Retry-After", ctx.exception.headers)
            # Separate IP is unaffected.
            enforce_public_rate_limit(req_b, bucket_name="test")


if __name__ == "__main__":
    unittest.main()
