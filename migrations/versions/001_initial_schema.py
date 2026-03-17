"""Initial schema - all tables for PriceTracker.

Revision ID: 001
Revises: None
Create Date: 2026-03-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Competitors
    op.create_table(
        "competitors",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("base_url", sa.String(500), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true"),
        sa.Column("scrape_interval_hours", sa.Integer(), server_default="24"),
        sa.Column("last_scraped_at", sa.DateTime(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )

    # Scraper configs
    op.create_table(
        "scraper_configs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competitor_id", sa.Integer(), sa.ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("config_type", sa.String(50), server_default="auto"),
        sa.Column("price_selector", sa.String(500), nullable=True),
        sa.Column("sale_price_selector", sa.String(500), nullable=True),
        sa.Column("name_selector", sa.String(500), nullable=True),
        sa.Column("stock_selector", sa.String(500), nullable=True),
        sa.Column("needs_javascript", sa.Boolean(), server_default="true"),
        sa.Column("request_delay_ms", sa.Integer(), server_default="3000"),
        sa.Column("custom_headers", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )

    # Scrape jobs (before tracked_products since price_history references it)
    op.create_table(
        "scrape_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competitor_id", sa.Integer(), sa.ForeignKey("competitors.id"), nullable=True),
        sa.Column("status", sa.String(50), server_default="pending"),
        sa.Column("total_products", sa.Integer(), server_default="0"),
        sa.Column("scraped_count", sa.Integer(), server_default="0"),
        sa.Column("error_count", sa.Integer(), server_default="0"),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("error_log", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    # Tracked products
    op.create_table(
        "tracked_products",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competitor_id", sa.Integer(), sa.ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("beam_article_id", sa.Integer(), nullable=True),
        sa.Column("beam_article_number", sa.String(100), nullable=True),
        sa.Column("beam_article_name", sa.String(500), nullable=True),
        sa.Column("beam_selling_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("competitor_url", sa.String(2000), nullable=False),
        sa.Column("competitor_product_name", sa.String(500), nullable=True),
        sa.Column("competitor_sku", sa.String(200), nullable=True),
        sa.Column("match_confidence", sa.Numeric(5, 2), server_default="0"),
        sa.Column("match_confirmed", sa.Boolean(), server_default="false"),
        sa.Column("is_active", sa.Boolean(), server_default="true"),
        sa.Column("last_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("last_currency", sa.String(3), server_default="EUR"),
        sa.Column("last_scraped_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("consecutive_errors", sa.Integer(), server_default="0"),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.UniqueConstraint("competitor_id", "competitor_url", name="uq_competitor_url"),
    )

    # Price history
    op.create_table(
        "price_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tracked_product_id", sa.Integer(), sa.ForeignKey("tracked_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("price", sa.Numeric(10, 2), nullable=False),
        sa.Column("currency", sa.String(3), server_default="EUR"),
        sa.Column("was_on_sale", sa.Boolean(), server_default="false"),
        sa.Column("sale_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("stock_status", sa.String(50), nullable=True),
        sa.Column("scraped_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("scrape_job_id", sa.Integer(), sa.ForeignKey("scrape_jobs.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )
    op.create_index("idx_price_history_product_date", "price_history", ["tracked_product_id", sa.text("scraped_at DESC")])

    # Price alerts
    op.create_table(
        "price_alerts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tracked_product_id", sa.Integer(), sa.ForeignKey("tracked_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("alert_type", sa.String(50), nullable=True),
        sa.Column("my_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("competitor_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("price_difference", sa.Numeric(10, 2), nullable=True),
        sa.Column("percentage_difference", sa.Numeric(5, 2), nullable=True),
        sa.Column("is_read", sa.Boolean(), server_default="false"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    # Beam articles cache
    op.create_table(
        "beam_articles",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("beam_id", sa.Integer(), unique=True, nullable=False),
        sa.Column("article_number", sa.String(100), nullable=True),
        sa.Column("article_name", sa.String(500), nullable=True),
        sa.Column("selling_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("purchase_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("currency", sa.String(3), server_default="EUR"),
        sa.Column("category_1", sa.String(100), nullable=True),
        sa.Column("category_2", sa.String(100), nullable=True),
        sa.Column("category_3", sa.String(100), nullable=True),
        sa.Column("supplier_name", sa.String(200), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )

    # Settings
    op.create_table(
        "settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(100), unique=True, nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("settings")
    op.drop_table("beam_articles")
    op.drop_table("price_alerts")
    op.drop_index("idx_price_history_product_date", table_name="price_history")
    op.drop_table("price_history")
    op.drop_table("tracked_products")
    op.drop_table("scrape_jobs")
    op.drop_table("scraper_configs")
    op.drop_table("competitors")
