"""batch_prompt_configs 新增 ai_model 欄位以支援管理中心指定批次 Gemini 模型。"""
from alembic import op
import sqlalchemy as sa

revision = "20261202_0028"
down_revision = "20261202_0027"
branch_labels = depends_on = None


def upgrade():
    # 非破壞性新增欄位：Null 代表自動選擇最新穩定（非 Lite）模型
    op.add_column(
        "batch_prompt_configs",
        sa.Column("ai_model", sa.String(length=120), nullable=True),
    )


def downgrade():
    op.drop_column("batch_prompt_configs", "ai_model")
