"""Unit tests for independent Life Calendar, recurrence expansion, ICS feed/parser, and access rules."""
from datetime import datetime, timezone
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from app.api.auth import _enforce_general_user_route
from app.api.life_calendar import (
    LifeCalendarEventWrite,
    _validate_external_ical_url,
    expand_recurring_event,
    parse_external_ics,
    render_ics_feed,
)
from app.models.life_calendar import LifeCalendarEvent


class LifeCalendarUnitTests(unittest.TestCase):
    def test_event_write_validation(self):
        ok_timed = LifeCalendarEventWrite(
            summary="回診",
            start=datetime(2026, 12, 26, 1, 0, tzinfo=timezone.utc),
            end=datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc),
            recurrence="weekly",
        )
        self.assertEqual(ok_timed.recurrence, "weekly")

        ok_all_day = LifeCalendarEventWrite(
            summary="元旦",
            start_date="2027-01-01",
            end_date="2027-01-02",
        )
        self.assertEqual(ok_all_day.start_date, "2027-01-01")

        # Reject invalid/naive/mixed payloads
        with self.assertRaises(ValidationError):
            LifeCalendarEventWrite(
                summary="壞日期",
                start_date="2027-01-02",
                end_date="2027-01-02",
            )
        with self.assertRaises(ValidationError):
            LifeCalendarEventWrite(
                summary="無時區",
                start=datetime(2026, 12, 26, 9, 0),
                end=datetime(2026, 12, 26, 10, 0),
            )
        with self.assertRaises(ValidationError):
            LifeCalendarEventWrite(
                summary="混用",
                start_date="2027-01-01",
                end_date="2027-01-02",
                start=datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc),
                end=datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc),
            )

    def test_expand_recurring_monthly_clamps_month_end(self):
        row = LifeCalendarEvent(
            id="ev-monthly",
            user_sub="u1",
            summary="月底帳單",
            description="信用卡",
            location="",
            all_day=True,
            start_at=datetime(2026, 1, 31, 0, 0, tzinfo=timezone.utc),
            end_at=datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc),
            start_date="2026-01-31",
            end_date="2026-02-01",
            recurrence="monthly",
            source_kind="manual",
        )
        expanded = expand_recurring_event(
            row,
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            datetime(2026, 4, 1, tzinfo=timezone.utc),
        )
        dates = [item["start"]["date"] for item in expanded]
        self.assertEqual(dates, ["2026-01-31", "2026-02-28", "2026-03-31"])
        self.assertEqual(expanded[0]["id"], "ev-monthly")
        self.assertTrue(expanded[1]["id"].startswith("ev-monthly__occ__"))

    def test_render_ics_feed_and_roundtrip_parse(self):
        row_all_day = LifeCalendarEvent(
            id="ev-1",
            user_sub="u1",
            summary="市集活動, 免費",
            description="第一行\n第二行",
            location="華山;台北",
            all_day=True,
            start_at=datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc),
            end_at=datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc),
            start_date="2026-12-27",
            end_date="2026-12-28",
            recurrence="weekly",
            source_kind="manual",
        )
        row_timed = LifeCalendarEvent(
            id="ev-2",
            user_sub="u1",
            summary="牙醫回診",
            description="",
            location="大安區",
            all_day=False,
            start_at=datetime(2026, 12, 28, 2, 0, tzinfo=timezone.utc),
            end_at=datetime(2026, 12, 28, 3, 0, tzinfo=timezone.utc),
            recurrence="none",
            source_kind="manual",
        )
        ics = render_ics_feed([row_all_day, row_timed])
        self.assertIn("BEGIN:VCALENDAR", ics)
        self.assertIn("DTSTART;VALUE=DATE:20261227", ics)
        self.assertIn("RRULE:FREQ=WEEKLY", ics)
        self.assertIn("DTSTART:20261228T020000Z", ics)
        self.assertIn(r"SUMMARY:市集活動\, 免費", ics)

        parsed = parse_external_ics(
            ics,
            datetime(2026, 12, 1, tzinfo=timezone.utc),
            datetime(2027, 1, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["summary"], "市集活動, 免費")
        self.assertEqual(parsed[0]["location"], "華山;台北")
        self.assertTrue(parsed[0]["readonly"])
        self.assertEqual(parsed[0]["source"], "ical")
        self.assertEqual(parsed[1]["start"]["dateTime"], "2026-12-28T02:00:00Z")

    def test_external_ical_url_ssrf_guards(self):
        self.assertEqual(
            _validate_external_ical_url("https://calendar.google.com/calendar/ical/abc/basic.ics"),
            "https://calendar.google.com/calendar/ical/abc/basic.ics",
        )
        self.assertIsNone(_validate_external_ical_url("   "))
        for bad in (
            "http://calendar.google.com/basic.ics",
            "https://localhost/feed.ics",
            "https://127.0.0.1/feed.ics",
            "https://metadata.google.internal/computeMetadata/v1/",
            "https://internal.local/feed.ics",
        ):
            with self.assertRaises(HTTPException) as ctx:
                _validate_external_ical_url(bad)
            self.assertEqual(ctx.exception.status_code, 422)

    def test_general_user_route_allows_life_calendar(self):
        general = {"sub": "u-general", "email": "general@example.org"}
        with patch.dict(os.environ, {"ALLOWED_GOOGLE_EMAIL": "owner@example.org"}):
            for path in (
                "/api/v1/life-calendar/events",
                "/api/v1/life-calendar/sync",
                "/api/v1/life-calendar/sync/feed:rotate",
            ):
                req = Request({"type": "http", "method": "GET", "path": path, "headers": []})
                _enforce_general_user_route(req, general)


if __name__ == "__main__":
    unittest.main()
