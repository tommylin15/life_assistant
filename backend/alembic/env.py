from app.models.line_bridge import LineAccountLink, LineCaptureDraft  # noqa: F401
from app.models.line import LineBinding, LineLinkTicket, LineSession, LineEvent  # noqa: F401
from app.models.line_capture import LineCapture  # noqa: F401
from app.models.food_discount import FoodDiscount  # noqa: F401
from app.models.geo_location import GeoLocation  # noqa: F401
from app.models.batch_report import BatchPromptConfig, BatchRunReport  # noqa: F401
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config import settings
from app.db.session import Base
from app.models.drive import (  # noqa: F401
    DriveDocument,
    DriveDocumentEnrichmentRun,
    DriveEnrichmentSettings,
    DriveNoteLinkSuggestion,
    DriveWorkspace,
    DriveWorkspaceDocument,
    NoteDriveDocument,
    ProjectDriveDocument,
)
from app.models.ai_provider_preference import AIProviderPreference  # noqa: F401
from app.models.curated import CuratedActivity, FeatureRollout, UserUIPreference, LifeAIPolicy  # noqa: F401
from app.models.curated_actions import CuratedPersonalAction  # noqa: F401
from app.models.free_events import (  # noqa: F401
    FreeEvent, FreeEventEvidence, FreeEventOrganizer,
    FreeEventRegistrationOpportunity, FreeEventSession, FreeEventSource,
    FreeEventIngestionLease, FreeEventSourceObservation, FreeEventCandidateQueue,
)
from app.models.execution_log import ExecutionLog  # noqa: F401
from app.models.google_integration import GoogleConnection, GoogleOAuthState  # noqa: F401
from app.models.gmail_radar import GmailRadarItem, GmailRadarScanState, GmailRadarSeen  # noqa: F401
from app.models.life_login_session import LifeLoginSession  # noqa: F401
from app.models.habit import Habit, HabitCompletion  # noqa: F401
from app.models.migration_support import (  # noqa: F401
    CalendarEventRef,
    ChecklistItem,
    EntityTag,
    GmailRef,
    LegacyActivityLog,
    LegacyAttachment,
    LegacyKeyValueState,
    LegacyMigrationRow,
    Reminder,
    Tag,
)
from app.models.note import Note, NoteLink  # noqa: F401
from app.models.project import Project  # noqa: F401
from app.models.shopping import ShoppingItem, ShoppingList  # noqa: F401
from app.models.task import Task  # noqa: F401
from app.models.template import Template  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
target_metadata = Base.metadata
MIGRATION_LOCK_ID = 7520250925


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    is_postgresql = connection.dialect.name == "postgresql"
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        if is_postgresql:
            connection.execute(
                text("SELECT pg_advisory_xact_lock(:lock_id)"),
                {"lock_id": MIGRATION_LOCK_ID},
            )
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

