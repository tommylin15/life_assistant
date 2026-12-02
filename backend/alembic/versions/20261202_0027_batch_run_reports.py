"""新增 batch_run_reports 與 batch_prompt_configs 資料表。"""
from alembic import op
import sqlalchemy as sa

revision = "20261202_0027"
down_revision = "20261101_0026"
branch_labels = depends_on = None


def upgrade():
    # 每日批次執行報告表
    op.create_table(
        "batch_run_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_type", sa.String(40), nullable=False),
        sa.Column("run_date", sa.Date(), nullable=False),
        sa.Column("batch_id", sa.String(120), nullable=False, unique=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("trigger_source", sa.String(32), nullable=False, server_default="cloud_scheduler"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("new_items_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_items_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expired_items_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unchanged_items_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("blocked_sources", sa.JSON(), nullable=False),
        sa.Column("ai_prompt_version", sa.String(64), nullable=False),
        sa.Column("ai_prompt_full", sa.Text(), nullable=False),
        sa.Column("ai_model_used", sa.String(120)),
        sa.Column("has_prompt_suggestion", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("suggested_prompt_changes", sa.JSON(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_batch_run_reports_batch_type", "batch_run_reports", ["batch_type"])
    op.create_index("ix_batch_run_reports_run_date", "batch_run_reports", ["run_date"])
    op.create_index("ix_batch_run_reports_type_date", "batch_run_reports", ["batch_type", "run_date"])

    # 批次 AI 執行指令設定表
    op.create_table(
        "batch_prompt_configs",
        sa.Column("batch_type", sa.String(40), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.String(255)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("batch_prompt_configs")
    op.drop_index("ix_batch_run_reports_type_date", table_name="batch_run_reports")
    op.drop_index("ix_batch_run_reports_run_date", table_name="batch_run_reports")
    op.drop_index("ix_batch_run_reports_batch_type", table_name="batch_run_reports")
    op.drop_table("batch_run_reports")
