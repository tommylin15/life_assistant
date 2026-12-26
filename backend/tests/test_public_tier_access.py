"""Unit tests for 3-tier access control (public / authenticated / owner), security hardening, and performance."""
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import config as app_config
from app.api.auth import _enforce_general_user_route
from app.api.curated import sanitize_handoff_details
from app.api.ui_policies import PUBLIC_FEATURES, _permitted_for_account
from app.main import app
from app.services import public_rate_limit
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

    def test_public_rate_limiter_bounds_tracked_keys(self):
        with patch.object(public_rate_limit, "MAX_TRACKED_KEYS", 5):
            for idx in range(20):
                enforce_public_rate_limit(
                    _make_request("/api/v1/free-events/curated", f"198.51.100.{idx + 1}"),
                    bucket_name="bound_test",
                )
            self.assertLessEqual(len(public_rate_limit._buckets), 5)

    def test_sanitize_handoff_details_filters_internal_fields_for_anonymous(self):
        raw = {
            "record_type": "main",
            "venue": "華山文創園區",
            "organizer": "主辦單位",
            "official_url": "https://example.org/event",
            "verification_status": "verified",
            "internal_audit_note": "secret-note",
            "raw_payload": {"debug": True},
            "run_id": "tw-discovery-20261226",
        }
        anon = sanitize_handoff_details(raw, is_anonymous=True)
        self.assertEqual(anon["venue"], "華山文創園區")
        self.assertEqual(anon["organizer"], "主辦單位")
        self.assertNotIn("internal_audit_note", anon)
        self.assertNotIn("raw_payload", anon)
        self.assertNotIn("run_id", anon)

        signed_in = sanitize_handoff_details(raw, is_anonymous=False)
        self.assertIn("run_id", signed_in)

    def test_security_headers_and_cors_allowlist(self):
        client = TestClient(app)
        allowed = client.get("/health", headers={"Origin": "https://gen-lang-client-0593591102.web.app"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.headers.get("access-control-allow-origin"), "https://gen-lang-client-0593591102.web.app")
        self.assertEqual(allowed.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(allowed.headers.get("x-frame-options"), "DENY")
        self.assertEqual(allowed.headers.get("referrer-policy"), "strict-origin-when-cross-origin")
        self.assertIn("geolocation=(self)", allowed.headers.get("permissions-policy", ""))

        blocked = client.get("/health", headers={"Origin": "https://evil.example.com"})
        self.assertEqual(blocked.status_code, 200)
        self.assertIsNone(blocked.headers.get("access-control-allow-origin"))

    def test_bundle_known_keys_include_token_encryption_key(self):
        self.assertIn("GOOGLE_TOKEN_ENCRYPTION_KEY", app_config.COLON_COMMA_BUNDLE_KEYS)


if __name__ == "__main__":
    unittest.main()
