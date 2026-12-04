"""Add geo_locations persistent geocode cache table for unified map layers."""
from alembic import op
import sqlalchemy as sa

revision = "20261204_0029"
down_revision = "20261202_0028"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "geo_locations",
        sa.Column("location_key", sa.String(64), primary_key=True),
        sa.Column("city", sa.String(64)),
        sa.Column("district", sa.String(100)),
        sa.Column("raw_query", sa.String(600), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("precision", sa.String(32), nullable=False, server_default="unmapped"),
        sa.Column("provider", sa.String(32), nullable=False, server_default="none"),
        sa.Column("formatted_address", sa.String(600), nullable=True),
        sa.Column("google_place_id", sa.String(255), nullable=True),
        sa.Column("status", sa.String(24), nullable=False, server_default="ok"),
        sa.Column(
            "geocoded_at",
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
    op.create_index("ix_geo_locations_precision", "geo_locations", ["precision"])
    op.create_index("ix_geo_locations_city_district", "geo_locations", ["city", "district"])


def downgrade():
    op.drop_index("ix_geo_locations_city_district", table_name="geo_locations")
    op.drop_index("ix_geo_locations_precision", table_name="geo_locations")
    op.drop_table("geo_locations")
