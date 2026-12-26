"""Independent Life Calendar CRUD + zero-OAuth Google/Apple ICS sync + optional Google OAuth merge."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import ipaddress
import logging
import re
import secrets
import socket
import time
from typing import Literal
from urllib.parse import urlsplit
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_user
from app.api.google_integrations import CALENDAR_EVENTS_URL, SERVICE_SCOPES, _request_google
from app.api.ui_policies import feature_gate
from app.db.session import get_db
from app.models.google_integration import GoogleConnection
from app.models.life_calendar import LifeCalendarEvent, LifeCalendarSyncSetting
from app.services.google_oauth import granted_services

logger = logging.getLogger(__name__)

# Authenticated user calendar router (gated by calendar feature rollout).
router = APIRouter(prefix="/life-calendar", tags=["life-calendar"])
# Public token-authenticated ICS feed router (fetched by Google / Apple Calendar servers).
feed_router = APIRouter(prefix="/life-calendar", tags=["life-calendar-feed"])

RecurrenceKind = Literal["none", "daily", "weekly", "monthly", "yearly"]
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MAX_OCCURRENCES = 120
_ICAL_CACHE_TTL = 300.0
_ICAL_CACHE_MAX = 256
_ICAL_MAX_BYTES = 1_500_000
_ical_cache: dict[str, tuple[float, list[dict]]] = {}


class LifeCalendarEventWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=5000)
    location: str = Field(default="", max_length=1000)
    start: datetime | None = None
    end: datetime | None = None
    start_date: str | None = Field(default=None, max_length=10)
    end_date: str | None = Field(default=None, max_length=10)
    recurrence: RecurrenceKind = "none"
    sync_to_google: bool = False

    @model_validator(mode="after")
    def validate_times(self):
        has_dates = self.start_date is not None or self.end_date is not None
        has_times = self.start is not None or self.end is not None
        if has_dates and has_times:
            raise ValueError("Provide either start_date/end_date or start/end, not both")
        if has_dates:
            if not self.start_date or not self.end_date:
                raise ValueError("Both start_date and end_date are required for all-day events")
            if not _DATE_RE.match(self.start_date) or not _DATE_RE.match(self.end_date):
                raise ValueError("Dates must use YYYY-MM-DD format")
            d1 = date.fromisoformat(self.start_date)
            d2 = date.fromisoformat(self.end_date)
            if d2 <= d1:
                raise ValueError("end_date must be after start_date (exclusive)")
        elif has_times:
            if not self.start or not self.end:
                raise ValueError("Both start and end are required for timed events")
            if self.start.utcoffset() is None or self.end.utcoffset() is None:
                raise ValueError("Timed events require timezone-aware timestamps")
            if self.end <= self.start:
                raise ValueError("end must be after start")
        else:
            raise ValueError("Either start_date/end_date or start/end is required")
        return self


class ExternalIcalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    external_ical_url: str | None = Field(default=None, max_length=2048)


def _validate_external_ical_url(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    url = raw.strip()
    if any(ch.isspace() for ch in url):
        raise HTTPException(422, "iCal URL must not contain whitespace")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not host or "." not in host:
        raise HTTPException(422, "External iCal URL must be a valid public HTTPS URL")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise HTTPException(422, "Credentials and nonstandard ports are not allowed")
    if host in {"localhost", "metadata.google.internal"} or host.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise HTTPException(422, "Private host is not allowed")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise HTTPException(422, "Literal IP addresses are not allowed")
    return url


def _is_public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return False
    if not infos:
        return False
    for _, _, _, _, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
    return True


def _add_months(d: date, months: int) -> date:
    total = (d.year * 12 + (d.month - 1)) + months
    year = total // 12
    month = (total % 12) + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _advance_datetime(dt: datetime, recurrence: str, step: int) -> datetime:
    if recurrence == "daily":
        return dt + timedelta(days=step)
    if recurrence == "weekly":
        return dt + timedelta(weeks=step)
    if recurrence == "monthly":
        target = _add_months(dt.date(), step)
        return dt.replace(year=target.year, month=target.month, day=target.day)
    if recurrence == "yearly":
        target = _add_months(dt.date(), step * 12)
        return dt.replace(year=target.year, month=target.month, day=target.day)
    return dt


def _serialize_event(
    row: LifeCalendarEvent,
    *,
    occ_id: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    if row.all_day:
        s_date = start_date or row.start_date or row.start_at.date().isoformat()
        e_date = end_date or row.end_date or row.end_at.date().isoformat()
        start_obj: dict = {"date": s_date}
        end_obj: dict = {"date": e_date}
    else:
        s_dt = (start_at or row.start_at).astimezone(timezone.utc)
        e_dt = (end_at or row.end_at).astimezone(timezone.utc)
        start_obj = {"dateTime": s_dt.isoformat().replace("+00:00", "Z")}
        end_obj = {"dateTime": e_dt.isoformat().replace("+00:00", "Z")}
    return {
        "id": occ_id or row.id,
        "base_id": row.id,
        "summary": row.summary,
        "description": row.description or "",
        "location": row.location or "",
        "start": start_obj,
        "end": end_obj,
        "recurrence": row.recurrence or "none",
        "source": "life",
        "source_kind": row.source_kind or "manual",
        "google_event_id": row.google_event_id,
        "readonly": False,
    }


def expand_recurring_event(
    row: LifeCalendarEvent,
    window_start: datetime,
    window_end: datetime,
) -> list[dict]:
    """Expand a LifeCalendarEvent (single or recurring) into occurrences overlapping [window_start, window_end)."""
    rec = (row.recurrence or "none").lower()
    if rec == "none":
        if row.start_at < window_end and row.end_at > window_start:
            return [_serialize_event(row)]
        return []

    duration = row.end_at - row.start_at
    if duration <= timedelta(0):
        duration = timedelta(days=1) if row.all_day else timedelta(hours=1)

    results: list[dict] = []
    # Fast-forward initial step near window_start to avoid scanning thousands of old occurrences.
    step = 0
    if row.end_at < window_start:
        delta_days = (window_start - row.start_at).days
        if rec == "daily":
            step = max(0, delta_days - 2)
        elif rec == "weekly":
            step = max(0, (delta_days // 7) - 2)
        elif rec == "monthly":
            step = max(0, (delta_days // 31) - 2)
        elif rec == "yearly":
            step = max(0, (delta_days // 366) - 2)

    base_s_date = date.fromisoformat(row.start_date) if row.all_day and row.start_date else row.start_at.date()
    span_days = max(1, (date.fromisoformat(row.end_date) - base_s_date).days) if row.all_day and row.end_date else 1

    iterations = 0
    while iterations < _MAX_OCCURRENCES * 4 and len(results) < _MAX_OCCURRENCES:
        iterations += 1
        if row.all_day:
            if rec == "daily":
                occ_s_date = base_s_date + timedelta(days=step)
            elif rec == "weekly":
                occ_s_date = base_s_date + timedelta(weeks=step)
            elif rec == "monthly":
                occ_s_date = _add_months(base_s_date, step)
            else:
                occ_s_date = _add_months(base_s_date, step * 12)
            occ_e_date = occ_s_date + timedelta(days=span_days)
            occ_start = datetime(occ_s_date.year, occ_s_date.month, occ_s_date.day, tzinfo=timezone.utc)
            occ_end = datetime(occ_e_date.year, occ_e_date.month, occ_e_date.day, tzinfo=timezone.utc)
            if occ_start >= window_end:
                break
            if occ_end > window_start:
                results.append(
                    _serialize_event(
                        row,
                        occ_id=row.id if step == 0 else f"{row.id}__occ__{occ_s_date.isoformat()}",
                        start_date=occ_s_date.isoformat(),
                        end_date=occ_e_date.isoformat(),
                    )
                )
        else:
            occ_start = _advance_datetime(row.start_at, rec, step)
            occ_end = occ_start + duration
            if occ_start >= window_end:
                break
            if occ_end > window_start:
                results.append(
                    _serialize_event(
                        row,
                        occ_id=row.id if step == 0 else f"{row.id}__occ__{step}",
                        start_at=occ_start,
                        end_at=occ_end,
                    )
                )
        step += 1

    return results


def _ics_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def render_ics_feed(events: list[LifeCalendarEvent]) -> str:
    """Render RFC 5545 VCALENDAR text for Google / Apple Calendar subscription."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Life Assistant//Life Calendar//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Life 生活助理行事曆",
        "X-WR-TIMEZONE:Asia/Taipei",
    ]
    now_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for row in events:
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{row.id}@life-assistant.app")
        lines.append(f"DTSTAMP:{now_stamp}")
        if row.all_day:
            s_str = (row.start_date or row.start_at.date().isoformat()).replace("-", "")
            e_str = (row.end_date or row.end_at.date().isoformat()).replace("-", "")
            lines.append(f"DTSTART;VALUE=DATE:{s_str}")
            lines.append(f"DTEND;VALUE=DATE:{e_str}")
        else:
            lines.append(f"DTSTART:{row.start_at.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")
            lines.append(f"DTEND:{row.end_at.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")
        lines.append(f"SUMMARY:{_ics_escape(row.summary)}")
        if row.description:
            lines.append(f"DESCRIPTION:{_ics_escape(row.description)}")
        if row.location:
            lines.append(f"LOCATION:{_ics_escape(row.location)}")
        rec = (row.recurrence or "none").lower()
        if rec in ("daily", "weekly", "monthly", "yearly"):
            lines.append(f"RRULE:FREQ={rec.upper()}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _ics_unescape(value: str) -> str:
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def _parse_ics_dt(raw_key: str, raw_val: str) -> tuple[bool, datetime | None, str | None]:
    val = raw_val.strip()
    if "VALUE=DATE" in raw_key.upper() or (len(val) == 8 and val.isdigit()):
        try:
            d = date(int(val[0:4]), int(val[4:6]), int(val[6:8]))
            return True, datetime(d.year, d.month, d.day, tzinfo=timezone.utc), d.isoformat()
        except ValueError:
            return True, None, None
    try:
        if val.endswith("Z"):
            dt = datetime.strptime(val, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        else:
            # Treat floating/TZID timestamps conservatively as Asia/Taipei (+08:00).
            dt = datetime.strptime(val[:15], "%Y%m%dT%H%M%S").replace(
                tzinfo=timezone(timedelta(hours=8))
            ).astimezone(timezone.utc)
        return False, dt, None
    except ValueError:
        return False, None, None


def parse_external_ics(text: str, window_start: datetime, window_end: datetime) -> list[dict]:
    """Lightweight RFC 5545 VEVENT parser for read-only external Google iCal URLs."""
    # Unfold CRLF/LF + space/tab continuation lines.
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    events: list[dict] = []
    in_event = False
    current: dict[str, tuple[str, str]] = {}

    for line in unfolded.splitlines():
        line = line.strip()
        if line == "BEGIN:VEVENT":
            in_event = True
            current = {}
            continue
        if line == "END:VEVENT" and in_event:
            in_event = False
            s_entry = current.get("DTSTART")
            if not s_entry:
                continue
            all_day, s_dt, s_date = _parse_ics_dt(s_entry[0], s_entry[1])
            if s_dt is None:
                continue
            e_entry = current.get("DTEND")
            if e_entry:
                _, e_dt, e_date = _parse_ics_dt(e_entry[0], e_entry[1])
            else:
                e_dt, e_date = None, None
            if e_dt is None:
                e_dt = s_dt + (timedelta(days=1) if all_day else timedelta(hours=1))
                e_date = e_dt.date().isoformat() if all_day else None
            if s_dt < window_end and e_dt > window_start:
                uid = (current.get("UID") or ("", ""))[1] or hashlib.sha256(
                    f"{s_entry[1]}:{(current.get('SUMMARY') or ('', ''))[1]}".encode()
                ).hexdigest()[:20]
                summary = _ics_unescape((current.get("SUMMARY") or ("", "外部行程"))[1])
                description = _ics_unescape((current.get("DESCRIPTION") or ("", ""))[1])
                location = _ics_unescape((current.get("LOCATION") or ("", ""))[1])
                events.append(
                    {
                        "id": f"ical:{uid}",
                        "base_id": f"ical:{uid}",
                        "summary": summary or "外部行程",
                        "description": description,
                        "location": location,
                        "start": {"date": s_date}
                        if all_day
                        else {"dateTime": s_dt.isoformat().replace("+00:00", "Z")},
                        "end": {"date": e_date or e_dt.date().isoformat()}
                        if all_day
                        else {"dateTime": e_dt.isoformat().replace("+00:00", "Z")},
                        "recurrence": "none",
                        "source": "ical",
                        "source_kind": "external_ical",
                        "google_event_id": None,
                        "readonly": True,
                    }
                )
            continue
        if in_event and ":" in line:
            key_part, val_part = line.split(":", 1)
            base_key = key_part.split(";", 1)[0].upper()
            if base_key in ("UID", "SUMMARY", "DESCRIPTION", "LOCATION", "DTSTART", "DTEND"):
                current[base_key] = (key_part, val_part)

    return events


async def _fetch_external_ical_events(
    url: str, window_start: datetime, window_end: datetime
) -> list[dict]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if parsed.scheme != "https" or not _is_public_host(host):
        return []

    cache_key = hashlib.sha256(
        f"{url}|{window_start.date().isoformat()}|{window_end.date().isoformat()}".encode()
    ).hexdigest()
    now = time.monotonic()
    cached = _ical_cache.get(cache_key)
    if cached and (now - cached[0]) < _ICAL_CACHE_TTL:
        return list(cached[1])

    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            res = await client.get(url, headers={"Accept": "text/calendar, text/plain"})
        if res.status_code != 200 or len(res.content) > _ICAL_MAX_BYTES:
            return []
        items = parse_external_ics(res.text, window_start, window_end)
        if len(_ical_cache) >= _ICAL_CACHE_MAX:
            _ical_cache.clear()
        _ical_cache[cache_key] = (now, items)
        return list(items)
    except Exception as exc:
        logger.warning("external_ical_fetch_failed error=%s", type(exc).__name__)
        return []


def _to_google_payload(body: LifeCalendarEventWrite) -> dict:
    payload: dict = {
        "summary": body.summary,
        "description": body.description,
        "location": body.location,
    }
    if body.start_date and body.end_date:
        payload["start"] = {"date": body.start_date}
        payload["end"] = {"date": body.end_date}
    elif body.start and body.end:
        payload["start"] = {"dateTime": body.start.astimezone(timezone.utc).isoformat()}
        payload["end"] = {"dateTime": body.end.astimezone(timezone.utc).isoformat()}
    if body.recurrence != "none":
        payload["recurrence"] = [f"RRULE:FREQ={body.recurrence.upper()}"]
    return payload


def _extract_datetimes(body: LifeCalendarEventWrite) -> tuple[bool, datetime, datetime, str | None, str | None]:
    if body.start_date and body.end_date:
        d1 = date.fromisoformat(body.start_date)
        d2 = date.fromisoformat(body.end_date)
        return (
            True,
            datetime(d1.year, d1.month, d1.day, tzinfo=timezone.utc),
            datetime(d2.year, d2.month, d2.day, tzinfo=timezone.utc),
            body.start_date,
            body.end_date,
        )
    assert body.start is not None and body.end is not None
    return (
        False,
        body.start.astimezone(timezone.utc),
        body.end.astimezone(timezone.utc),
        None,
        None,
    )


async def _has_google_calendar_token(db: AsyncSession, user_sub: str) -> bool:
    try:
        conn = await db.get(GoogleConnection, user_sub)
    except Exception:
        return False
    if conn is None:
        return False
    return "calendar" in granted_services(conn.scopes or "")


@router.get("/events")
async def list_life_calendar_events(
    response: Response,
    time_min: datetime = Query(...),
    time_max: datetime = Query(...),
    include_google: bool = Query(True),
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    if time_min.utcoffset() is None or time_max.utcoffset() is None or time_max <= time_min:
        raise HTTPException(422, "Invalid time_min/time_max range")
    if (time_max - time_min).days > 400:
        raise HTTPException(422, "Requested range exceeds maximum 400 days")

    w_start = time_min.astimezone(timezone.utc)
    w_end = time_max.astimezone(timezone.utc)

    rows = (
        await db.scalars(
            select(LifeCalendarEvent).where(
                LifeCalendarEvent.user_sub == user["sub"],
                or_(
                    and_(LifeCalendarEvent.start_at < w_end, LifeCalendarEvent.end_at > w_start),
                    and_(LifeCalendarEvent.recurrence != "none", LifeCalendarEvent.start_at < w_end),
                ),
            )
        )
    ).all()

    events: list[dict] = []
    linked_google_ids: set[str] = set()
    for row in rows:
        if row.google_event_id:
            linked_google_ids.add(row.google_event_id)
        events.extend(expand_recurring_event(row, w_start, w_end))

    setting = await db.get(LifeCalendarSyncSetting, user["sub"])
    if setting and setting.external_ical_url:
        ical_items = await _fetch_external_ical_events(setting.external_ical_url, w_start, w_end)
        events.extend(ical_items)

    google_connected = await _has_google_calendar_token(db, user["sub"])
    if include_google and google_connected:
        try:
            res = await _request_google(
                db,
                user["sub"],
                SERVICE_SCOPES["calendar"][0],
                "GET",
                CALENDAR_EVENTS_URL,
                params={
                    "timeMin": w_start.isoformat().replace("+00:00", "Z"),
                    "timeMax": w_end.isoformat().replace("+00:00", "Z"),
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": "250",
                },
            )
            for item in res.json().get("items", []):
                gid = item.get("id")
                if not gid or gid in linked_google_ids:
                    continue
                events.append(
                    {
                        "id": f"gcal:{gid}",
                        "base_id": gid,
                        "summary": item.get("summary") or "未命名行程",
                        "description": item.get("description") or "",
                        "location": item.get("location") or "",
                        "start": item.get("start") or {},
                        "end": item.get("end") or {},
                        "recurrence": "none",
                        "source": "google",
                        "source_kind": "google_calendar",
                        "google_event_id": gid,
                        "readonly": False,
                    }
                )
        except Exception as exc:
            logger.warning("life_calendar_google_merge_skipped error=%s", type(exc).__name__)

    response.headers["Cache-Control"] = "no-store"
    return {
        "events": events,
        "google_connected": google_connected,
        "has_external_ical": bool(setting and setting.external_ical_url),
        "feed_enabled": bool(setting and setting.feed_token),
    }


@router.post("/events", status_code=201)
async def create_life_calendar_event(
    body: LifeCalendarEventWrite,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    all_day, start_at, end_at, start_date, end_date = _extract_datetimes(body)
    google_event_id: str | None = None
    if body.sync_to_google and await _has_google_calendar_token(db, user["sub"]):
        try:
            res = await _request_google(
                db,
                user["sub"],
                SERVICE_SCOPES["calendar"][0],
                "POST",
                CALENDAR_EVENTS_URL,
                json=_to_google_payload(body),
                preserve_transaction=True,
            )
            google_event_id = res.json().get("id")
        except Exception as exc:
            logger.warning("life_calendar_google_create_failed error=%s", type(exc).__name__)

    now = datetime.now(timezone.utc)
    row = LifeCalendarEvent(
        id=str(uuid.uuid4()),
        user_sub=user["sub"],
        summary=body.summary,
        description=body.description,
        location=body.location,
        all_day=all_day,
        start_at=start_at,
        end_at=end_at,
        start_date=start_date,
        end_date=end_date,
        recurrence=body.recurrence,
        source_kind="manual",
        google_event_id=google_event_id,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    await db.commit()
    return _serialize_event(row)


@router.patch("/events/{event_id}")
async def update_life_calendar_event(
    event_id: str,
    body: LifeCalendarEventWrite,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    base_id = event_id.split("__occ__", 1)[0]
    row = await db.get(LifeCalendarEvent, base_id)
    if row is None or row.user_sub != user["sub"]:
        raise HTTPException(404, "Calendar event not found")

    all_day, start_at, end_at, start_date, end_date = _extract_datetimes(body)
    row.summary = body.summary
    row.description = body.description
    row.location = body.location
    row.all_day = all_day
    row.start_at = start_at
    row.end_at = end_at
    row.start_date = start_date
    row.end_date = end_date
    row.recurrence = body.recurrence
    row.updated_at = datetime.now(timezone.utc)

    if row.google_event_id and await _has_google_calendar_token(db, user["sub"]):
        try:
            await _request_google(
                db,
                user["sub"],
                SERVICE_SCOPES["calendar"][0],
                "PATCH",
                f"{CALENDAR_EVENTS_URL}/{row.google_event_id}",
                json=_to_google_payload(body),
                preserve_transaction=True,
                allowed_status=(404, 410),
            )
        except Exception as exc:
            logger.warning("life_calendar_google_update_failed error=%s", type(exc).__name__)

    await db.commit()
    return _serialize_event(row)


@router.delete("/events/{event_id}", status_code=204)
async def delete_life_calendar_event(
    event_id: str,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    base_id = event_id.split("__occ__", 1)[0]
    row = await db.get(LifeCalendarEvent, base_id)
    if row is None or row.user_sub != user["sub"]:
        raise HTTPException(404, "Calendar event not found")

    if row.google_event_id and await _has_google_calendar_token(db, user["sub"]):
        try:
            await _request_google(
                db,
                user["sub"],
                SERVICE_SCOPES["calendar"][0],
                "DELETE",
                f"{CALENDAR_EVENTS_URL}/{row.google_event_id}",
                preserve_transaction=True,
                allowed_status=(404, 410),
            )
        except Exception as exc:
            logger.warning("life_calendar_google_delete_failed error=%s", type(exc).__name__)

    await db.delete(row)
    await db.commit()
    return Response(status_code=204)


def _build_feed_url(request: Request, token: str | None) -> str | None:
    if not token:
        return None
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/v1/life-calendar/feed/{token}.ics"


@router.get("/sync")
async def get_calendar_sync_settings(
    request: Request,
    response: Response,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    setting = await db.get(LifeCalendarSyncSetting, user["sub"])
    google_connected = await _has_google_calendar_token(db, user["sub"])
    response.headers["Cache-Control"] = "no-store"
    return {
        "feed_enabled": bool(setting and setting.feed_token),
        "feed_url": _build_feed_url(request, setting.feed_token if setting else None),
        "external_ical_url": setting.external_ical_url if setting else None,
        "google_connected": google_connected,
    }


@router.post("/sync/feed:rotate")
async def rotate_calendar_feed_token(
    request: Request,
    response: Response,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    setting = await db.get(LifeCalendarSyncSetting, user["sub"])
    now = datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    if setting is None:
        setting = LifeCalendarSyncSetting(
            user_sub=user["sub"], feed_token=token, updated_at=now
        )
        db.add(setting)
    else:
        setting.feed_token = token
        setting.updated_at = now
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {
        "feed_enabled": True,
        "feed_url": _build_feed_url(request, token),
    }


@router.delete("/sync/feed")
async def revoke_calendar_feed_token(
    response: Response,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    setting = await db.get(LifeCalendarSyncSetting, user["sub"])
    if setting is not None:
        setting.feed_token = None
        setting.updated_at = datetime.now(timezone.utc)
        await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"feed_enabled": False, "feed_url": None}


@router.put("/sync/ical")
async def update_external_ical_url(
    body: ExternalIcalUpdate,
    response: Response,
    user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    cleaned = _validate_external_ical_url(body.external_ical_url)
    setting = await db.get(LifeCalendarSyncSetting, user["sub"])
    now = datetime.now(timezone.utc)
    if setting is None:
        setting = LifeCalendarSyncSetting(
            user_sub=user["sub"], external_ical_url=cleaned, updated_at=now
        )
        db.add(setting)
    else:
        setting.external_ical_url = cleaned
        setting.updated_at = now
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"external_ical_url": cleaned}


@feed_router.get("/feed/{token}.ics")
async def export_life_calendar_ics(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    if not token or len(token) < 20 or len(token) > 64:
        raise HTTPException(404, "Calendar feed not found")
    setting = await db.scalar(
        select(LifeCalendarSyncSetting).where(LifeCalendarSyncSetting.feed_token == token)
    )
    if setting is None:
        raise HTTPException(404, "Calendar feed not found")
    rows = (
        await db.scalars(
            select(LifeCalendarEvent)
            .where(LifeCalendarEvent.user_sub == setting.user_sub)
            .order_by(LifeCalendarEvent.start_at.asc())
            .limit(1000)
        )
    ).all()
    ics_text = render_ics_feed(list(rows))
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="life-calendar.ics"',
            "Cache-Control": "private, max-age=300",
        },
    )
