"""Product suggestions table for auto-matching.

Revision ID: 002
Revises: 001
Create Date: 2026-03-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "product_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("beam_article_id", sa.Integer(), nullable=False, index=True),
        sa.Column("beam_article_name", sa.String(500), nullable=True),
        sa.Column("competitor_id", sa.Integer(), sa.ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("competitor_url", sa.String(2000), nullable=False),
        sa.Column("competitor_product_name", sa.String(500), nullable=True),
        sa.Column("competitor_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("competitor_currency", sa.String(3), server_default="EUR"),
        sa.Column("match_score", sa.Numeric(5, 2), server_default="0"),
        sa.Column("match_reasons", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(20), server_default="pending"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("product_suggestions")
