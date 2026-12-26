"""Versioned feature release, private UI preferences and non-secret AI admin.

Defaults preserve existing functionality. All writes are identity-checked and audited.
"""
import asyncio
import os
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import current_user, optional_current_user
from app.db.session import get_db
from app.errors import current_request_id
from app.models.curated import FeatureRollout, UserUIPreference, LifeAIPolicy
from app.models.execution_log import ExecutionLog
from app.models.drive import DriveDocumentEnrichmentRun

router = APIRouter(tags=["ui-and-admin"])
# Stable, code-owned routes: the database cannot supply executable paths.
FEATURES = {
    "line": ("/line/link.html", "LINE 生活助手"),
    "today": ("/today", "首頁"),
    "tasks": ("/tasks", "待辦"),
    "calendar": ("/calendar", "日曆"),
    "projects": ("/projects", "專案"),
    "notes": ("/more/notes", "筆記"),
    "habits": ("/more/habits", "習慣"),
    "shopping": ("/more/shopping", "購物"),
    "events": ("/more/curated", "活動精選"),
    "opportunities": ("/more/opportunities", "限時機會"),
    "explore": ("/more/explore", "活動探索"),
    "food_discounts": ("/more/food-discounts", "美食優惠"),
    "map": ("/more/map", "探索地圖"),
    "drive": ("/more/drive", "Google Drive"),
    "integrations": ("/integrations", "Google 整合"),
    "life_inbox": ("/capture", "生活收件匣／快速新增"),
    "gmail_radar": ("/more/gmail-radar", "Gmail 智慧事項雷達"),
}
DEFAULT_PINNED = ["tasks", "calendar", "projects"]
DEFAULT_MORE = ["notes", "habits", "events", "opportunities", "explore", "food_discounts", "map", "shopping", "drive", "gmail_radar", "integrations"]
DEFAULT_HOME = ["tasks", "calendar", "habits", "explore", "projects"]
# Keep legacy "attention" valid for old clients and stored layouts; the Web UI
# merges it into "tasks" without mutating tenant preferences or introducing DDL.
HOME_KEYS = set(DEFAULT_HOME) | {"notes", "shopping", "drive", "attention", "events", "opportunities", "food_discounts"}
AI_PROVIDERS = ["gemini", "gemini_lite", "groq", "openrouter", "openai", "codex"]
# Keep public-facing switches consistent with account-level route permissions.
# Drive and the retired events entry remain Owner-only even if a legacy DB
# rollout row incorrectly says enabled/all.
PUBLIC_FEATURES = frozenset({
    "opportunities", "explore", "food_discounts", "map",
})
GENERAL_ACCOUNT_FEATURES = frozenset({
    "today", "tasks", "calendar", "integrations", "projects", "notes",
    "habits", "shopping", "opportunities", "explore", "food_discounts", "map",
    "life_inbox", "gmail_radar", "line",
})
OWNER_ONLY_FEATURES = frozenset(FEATURES) - GENERAL_ACCOUNT_FEATURES


def _permitted_for_account(key: str, user: dict | None, status: str, audience: str) -> bool:
    if user is None:
        return (
            key in PUBLIC_FEATURES
            and status == "enabled"
            and audience == "all"
        )
    return (
        status not in ("hidden", "maintenance")
        and (audience == "all" or is_owner(user))
        and (status != "beta" or is_owner(user))
        and (is_owner(user) or key in GENERAL_ACCOUNT_FEATURES)
    )


def _default_rollout(key: str) -> tuple[str, str]:
    # New curated feature stays owner-only until actual V3 E2E release.
    return ("beta", "owner") if key in ("events", "opportunities", "explore", "food_discounts", "map", "life_inbox", "line") else ("enabled", "owner" if key in OWNER_ONLY_FEATURES else "all")



def is_owner(user: dict | None) -> bool:
    if not user:
        return False
    approved = os.environ.get("ALLOWED_GOOGLE_EMAIL", "").strip().casefold()
    return bool(approved and str(user.get("email", "")).strip().casefold() == approved)


def owner_only(user: dict = Depends(current_user)) -> dict:
    if not is_owner(user):
        raise HTTPException(403, "Owner access required")
    return user


def _audit(db: AsyncSession, user_sub: str, action: str, summary: str) -> None:
    db.add(ExecutionLog(
        id=str(uuid.uuid4()), request_id=current_request_id(),
        user_sub=user_sub, action_type=action, provider="life_assistant",
        status="success", result="updated", summary=summary,
        finished_at=datetime.now(timezone.utc),
    ))


async def _commit_versioned(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Concurrent settings change; reload") from exc


async def _verified_pre_0015_rollout_absence(
    db: AsyncSession, exc: ProgrammingError,
) -> bool:
    """Permit *existing* routes only on the known 0014 -> 0015 upgrade window.

    An unrelated PostgreSQL error, a dropped 0015 table after migration, or an
    unknown DB revision must NEVER silently disable owner rollout policies.
    """
    original = exc.orig
    state = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
        or getattr(getattr(original, "__cause__", None), "sqlstate", None)
    )
    if state != "42P01" or "feature_rollouts" not in str(original):
        return False
    await db.rollback()  # PostgreSQL aborts the transaction on UndefinedTable.
    revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
    if revision != "20261009_0014":
        raise HTTPException(503, "Feature rollout schema requires verified migration") from exc
    return True


async def effective_features(db: AsyncSession, user: dict | None) -> list[dict]:
    pre_0015 = False
    try:
        rows = (await db.execute(select(FeatureRollout))).scalars().all()
    except ProgrammingError as exc:
        if not await _verified_pre_0015_rollout_absence(db, exc):
            raise
        rows = []
        pre_0015 = True
    policies = {row.feature_key: row for row in rows}
    result = []
    for key, (path, title) in FEATURES.items():
        policy = policies.get(key)
        status, audience = (
            (policy.status, policy.audience) if policy else
            ("hidden", "owner") if (pre_0015 and key in ("events", "opportunities", "explore", "food_discounts", "map", "life_inbox", "line")) else
            _default_rollout(key)
        )
        permitted = _permitted_for_account(key, user, status, audience)
        if key == "line":
            from app.services.line_channel import configuration
            try:
                configuration()
            except HTTPException:
                permitted = False
        result.append({"key": key, "path": path, "title": title, "available": permitted,
                       "status": status, "audience": audience})
    by_key = {item["key"]: item for item in result}
    if "map" not in policies and "map" in by_key:
        by_key["map"]["available"] = (
            False
            if pre_0015
            else bool(
                by_key.get("explore", {}).get("available")
                or by_key.get("opportunities", {}).get("available")
                or by_key.get("food_discounts", {}).get("available")
            )
        )
    return result


def feature_gate(key: str):
    user_dep = optional_current_user if key in PUBLIC_FEATURES else current_user

    async def check(user: dict | None = Depends(user_dep), db: AsyncSession = Depends(get_db)):
        if not isinstance(db, AsyncSession):
            return  # Non-production mock session from unit tests.
        try:
            row = await db.get(FeatureRollout, key)
        except ProgrammingError as exc:
            if not await _verified_pre_0015_rollout_absence(db, exc):
                raise
            # Existing features retain their pre-rollout behavior while the
            # approved additive migration is pending; no new feature opens.
            if key in ("events", "opportunities", "explore", "food_discounts", "map", "life_inbox", "line"):
                raise HTTPException(503, "Curated feature requires verified migration") from exc
            return
        if key == "map" and row is None:
            dep_rows = (
                await db.execute(
                    select(FeatureRollout).where(
                        FeatureRollout.feature_key.in_(("explore", "opportunities", "food_discounts"))
                    )
                )
            ).scalars().all()
            dep_map = {r.feature_key: r for r in dep_rows}
            allowed = False
            for dep_key in ("explore", "opportunities", "food_discounts"):
                dep_row = dep_map.get(dep_key)
                dep_status, dep_audience = (
                    (dep_row.status, dep_row.audience) if dep_row else _default_rollout(dep_key)
                )
                if _permitted_for_account(dep_key, user, dep_status, dep_audience):
                    allowed = True
                    break
            if not allowed:
                raise HTTPException(403, "Feature is not available")
            return
        status, audience = (row.status, row.audience) if row else _default_rollout(key)
        if not _permitted_for_account(key, user, status, audience):
            raise HTTPException(403, "Feature is not available")
    return check


@router.get("/ui/features")
async def get_features(
    response: Response, user: dict | None = Depends(optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return {"features": await effective_features(db, user)}


def _default_prefs() -> dict:
    return {"revision": 0, "nav_mode": "auto", "pinned": list(DEFAULT_PINNED),
            "more_order": list(DEFAULT_MORE), "home_cards": list(DEFAULT_HOME)}


def _prefs_view(row: UserUIPreference | None) -> dict:
    if row is None:
        return _default_prefs()
    return {"revision": row.revision, "nav_mode": row.nav_mode,
            "pinned": row.pinned, "more_order": row.more_order, "home_cards": row.home_cards}


@router.get("/me/ui-preferences")
async def get_my_preferences(
    response: Response, user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    return _prefs_view(await db.get(UserUIPreference, user["sub"]))


class UIPreferencesWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    nav_mode: Literal["auto", "bottom", "sidebar"] = "auto"
    pinned: list[str] = Field(max_length=3)
    more_order: list[str] = Field(max_length=20)
    home_cards: list[str] = Field(max_length=15)

    @model_validator(mode="after")
    def valid_layout(self):
        for seq, allowed in ((self.pinned, set(FEATURES)-{"today"}),
                             (self.more_order, set(FEATURES)-{"today"}),
                             (self.home_cards, HOME_KEYS)):
            if len(seq) != len(set(seq)) or not set(seq).issubset(allowed):
                raise ValueError("Duplicate or unsupported layout key")
        if "today" in self.pinned or "today" in self.more_order:
            raise ValueError("Home is fixed")
        return self


@router.put("/me/ui-preferences")
async def put_my_preferences(
    body: UIPreferencesWrite, user: dict = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    current = await db.get(UserUIPreference, user["sub"])
    old_revision = current.revision if current else 0
    if body.expected_revision != old_revision:
        raise HTTPException(409, "UI preferences changed; reload")
    fields = body.model_dump(exclude={"expected_revision"})
    if current is None:
        db.add(UserUIPreference(user_sub=user["sub"], revision=1, **fields))
        revision = 1
    else:
        changed = await db.execute(
            update(UserUIPreference)
            .where(UserUIPreference.user_sub == user["sub"], UserUIPreference.revision == old_revision)
            .values(**fields, revision=old_revision + 1, updated_at=datetime.now(timezone.utc))
        )
        if changed.rowcount != 1:
            await db.rollback()
            raise HTTPException(409, "Concurrent layout change")
        revision = old_revision + 1
    _audit(db, user["sub"], "ui.preferences.update", "Personal layout changed")
    await _commit_versioned(db)
    return {**fields, "revision": revision}


@router.get("/admin/feature-rollouts")
async def get_rollouts(
    response: Response, _owner: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    policies = {r.feature_key: r for r in (await db.execute(select(FeatureRollout))).scalars().all()}
    response.headers["Cache-Control"] = "no-store"
    return {"features": [
        {"key": key, "title": title, "status": policies[key].status if key in policies else _default_rollout(key)[0],
         "audience": policies[key].audience if key in policies else _default_rollout(key)[1],
         "revision": policies[key].revision if key in policies else 0,
         "public_capable": key in GENERAL_ACCOUNT_FEATURES}
        for key, (_, title) in FEATURES.items()
    ]}


class FeatureWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    expected_revision: int = Field(ge=0)
    status: Literal["hidden", "beta", "enabled", "maintenance"]
    audience: Literal["all", "owner"] = "all"


@router.put("/admin/feature-rollouts")
async def put_rollout(
    body: FeatureWrite, user: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    if body.key not in FEATURES:
        raise HTTPException(422, "Unknown feature")
    if body.key in OWNER_ONLY_FEATURES and body.audience == "all":
        raise HTTPException(422, "This feature is restricted to Owner accounts")
    row = await db.get(FeatureRollout, body.key)
    revision = row.revision if row else 0
    if revision != body.expected_revision:
        raise HTTPException(409, "Concurrent rollout change")
    if row is None:
        db.add(FeatureRollout(feature_key=body.key, status=body.status,
                              audience=body.audience, revision=1))
        revision = 1
    else:
        result = await db.execute(
            update(FeatureRollout)
            .where(FeatureRollout.feature_key == body.key, FeatureRollout.revision == revision)
            .values(status=body.status, audience=body.audience,
                    revision=revision + 1, updated_at=datetime.now(timezone.utc))
        )
        if result.rowcount != 1:
            await db.rollback()
            raise HTTPException(409, "Concurrent rollout change")
        revision += 1
    _audit(db, user["sub"], "admin.feature_rollout.update", f"feature={body.key} state={body.status}")
    await _commit_versioned(db)
    return {"key": body.key, "status": body.status, "audience": body.audience, "revision": revision}


def _ai_view(row: LifeAIPolicy | None):
    return {"revision": row.revision if row else 0, "enabled": row.enabled if row else True,
            "allowed_providers": row.allowed_providers if row else list(AI_PROVIDERS)}


@router.get("/admin/ai/providers")
async def ai_providers(
    response: Response, _owner: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    from app import config
    policy = await db.get(LifeAIPolicy, "drive")
    configured = {
        key: bool(getattr(config.settings, f"{'gemini' if key == 'gemini_lite' else key}_api_key", "") or
                  os.environ.get(f"{'GEMINI' if key == 'gemini_lite' else key.upper()}_API_KEY", ""))
        for key in AI_PROVIDERS if key != "codex"
    }
    configured["codex"] = bool(config.settings.codex_primary_enabled)
    probes = (await db.execute(
        select(ExecutionLog)
        .where(ExecutionLog.action_type == "admin.ai.health_probe")
        .order_by(ExecutionLog.started_at.desc()).limit(60)
    )).scalars().all()
    most_recent = {}
    for event in probes:
        if event.entity_id in AI_PROVIDERS and event.entity_id not in most_recent:
            most_recent[event.entity_id] = event
    response.headers["Cache-Control"] = "no-store"
    return {"policy": _ai_view(policy),
            "providers": [{
                "key": k, "credential": "configured" if configured[k] else "missing",
                "direct_health": (
                    most_recent[k].result if k in most_recent
                    and most_recent[k].result in ("PASS", "FAIL") else "not_tested"
                ),
                "last_probe_at": most_recent[k].finished_at if k in most_recent else None,
            } for k in AI_PROVIDERS],
            "usage_cost": "not_instrumented"}


class AIPolicyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    enabled: bool
    allowed_providers: list[Literal["gemini", "gemini_lite", "groq", "openrouter", "openai", "codex"]] = Field(max_length=6)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.allowed_providers)) != len(self.allowed_providers):
            raise ValueError("Duplicate provider")
        return self


@router.put("/admin/ai/policy")
async def update_ai_policy(
    body: AIPolicyWrite, user: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(LifeAIPolicy, "drive")
    revision = row.revision if row else 0
    if revision != body.expected_revision:
        raise HTTPException(409, "Concurrent AI policy change")
    if row is None:
        db.add(LifeAIPolicy(policy_key="drive", revision=1, enabled=body.enabled,
                            allowed_providers=body.allowed_providers))
        revision = 1
    else:
        result = await db.execute(
            update(LifeAIPolicy).where(
                LifeAIPolicy.policy_key == "drive", LifeAIPolicy.revision == revision
            ).values(enabled=body.enabled, allowed_providers=body.allowed_providers,
                     revision=revision + 1, updated_at=datetime.now(timezone.utc))
        )
        if result.rowcount != 1:
            await db.rollback()
            raise HTTPException(409, "Concurrent AI policy change")
        revision += 1
    _audit(db, user["sub"], "admin.ai_policy.update", f"enabled={body.enabled}, revision={revision}")
    await _commit_versioned(db)
    return {"revision": revision, "enabled": body.enabled, "allowed_providers": body.allowed_providers}


@router.post("/admin/ai/probe/{provider_name}")
async def direct_ai_probe(
    provider_name: str,
    user: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    """A deliberately direct, owner-only harmless-fixture test; never fallback."""
    from app import config
    from app.services.ai_enrichment_provider import (
        AIProviderError, DocumentEnrichmentContext, UnavailableAIEnrichmentProvider,
        _setting, get_ai_enrichment_provider,
    )

    if provider_name not in AI_PROVIDERS:
        raise HTTPException(404, "Unknown AI provider")
    if provider_name == "codex":
        raise HTTPException(409, "Private owner Codex direct probe requires separate access verification")
    policy = await db.get(LifeAIPolicy, "drive")
    if policy is not None and (
        not policy.enabled or provider_name not in policy.allowed_providers
    ):
        raise HTTPException(409, "Provider disabled by platform policy")

    # Persistent 15-minute rate gate with a unique (owner, action, bucket) key.
    # A second request in the same bucket cannot start another paid model call.
    now = datetime.now(timezone.utc)
    bucket = int(now.timestamp() // 900)
    record = ExecutionLog(
        id=str(uuid.uuid4()), request_id=current_request_id(),
        action_id=f"{provider_name}:{bucket}",
        user_sub=user["sub"], action_type="admin.ai.health_probe",
        entity_type="ai_provider", entity_id=provider_name,
        provider=provider_name, status="running",
        summary="Direct provider fixture probe",
    )
    db.add(record)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(429, "Provider health probe already attempted recently")

    model_by_name = {
        "gemini": "latest-3-flash",
        "gemini_lite": "latest-3-flash-lite",
        "groq": _setting("ai_enrichment_fallback_model", "AI_ENRICHMENT_FALLBACK_MODEL"),
        "openrouter": _setting("ai_enrichment_tertiary_model", "AI_ENRICHMENT_TERTIARY_MODEL"),
        "openai": _setting("ai_enrichment_model", "AI_ENRICHMENT_MODEL"),
    }
    result = "FAIL"
    category = None
    try:
        adapter = get_ai_enrichment_provider(
            provider=provider_name, model=model_by_name[provider_name]
        )
        if isinstance(adapter, UnavailableAIEnrichmentProvider):
            raise AIProviderError("provider_unavailable")
        fixture = DocumentEnrichmentContext(
            document_id="synthetic-health-probe",
            title="Fixture: weekly planning checklist",
            mime_type="text/plain", document_text="A harmless weekly plan.",
        )
        async with asyncio.timeout(25):
            await adapter.suggest_tags(fixture)
        result = "PASS"
    except AIProviderError as exc:
        category = exc.code[:64]
    except TimeoutError:
        category = "timeout"
    except Exception:
        category = "provider_error"

    record.status = "success" if result == "PASS" else "failed"
    record.result = result
    record.error_category = category
    record.finished_at = datetime.now(timezone.utc)
    await db.commit()
    return {"provider": provider_name, "direct_health": result,
            "error_category": category, "probe_at": record.finished_at}


@router.get("/admin/ai/usage")
async def ai_usage(
    response: Response, _owner: dict = Depends(owner_only),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(DriveDocumentEnrichmentRun.provider, DriveDocumentEnrichmentRun.status, func.count())
        .group_by(DriveDocumentEnrichmentRun.provider, DriveDocumentEnrichmentRun.status)
    )).all()
    response.headers["Cache-Control"] = "no-store"
    return {"counts": [{"provider": provider, "status": status, "count": count}
                       for provider, status, count in rows],
            "tokens": None, "cost": None, "cost_status": "not_instrumented"}

