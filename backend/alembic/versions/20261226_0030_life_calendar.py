"""Add independent life_calendar_events and life_calendar_sync_settings tables."""
from alembic import op
import sqlalchemy as sa

revision = "20261226_0030"
down_revision = "20261204_0029"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "life_calendar_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_sub", sa.String(255), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("location", sa.String(1000), nullable=False, server_default=""),
        sa.Column("all_day", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("start_date", sa.String(10), nullable=True),
        sa.Column("end_date", sa.String(10), nullable=True),
        sa.Column("recurrence", sa.String(16), nullable=False, server_default="none"),
        sa.Column("source_kind", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("source_ref", sa.String(128), nullable=True),
        sa.Column("google_event_id", sa.String(255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_life_calendar_events_user_start_end",
        "life_calendar_events",
        ["user_sub", "start_at", "end_at"],
    )
    op.create_index(
        "ix_life_calendar_events_user_source",
        "life_calendar_events",
        ["user_sub", "source_kind", "source_ref"],
    )

    op.create_table(
        "life_calendar_sync_settings",
        sa.Column("user_sub", sa.String(255), primary_key=True),
        sa.Column("feed_token", sa.String(64), nullable=True),
        sa.Column("external_ical_url", sa.String(2048), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_life_calendar_sync_feed_token",
        "life_calendar_sync_settings",
        ["feed_token"],
        unique=True,
    )


def downgrade():
    op.drop_index("ix_life_calendar_sync_feed_token", table_name="life_calendar_sync_settings")
    op.drop_table("life_calendar_sync_settings")
    op.drop_index("ix_life_calendar_events_user_source", table_name="life_calendar_events")
    op.drop_index("ix_life_calendar_events_user_start_end", table_name="life_calendar_events")
    op.drop_table("life_calendar_events")
