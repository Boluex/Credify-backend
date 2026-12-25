"""Add account numbers, demo funding receipts, bills and event ticketing tables.

Revision ID: 0020_fintech_sandbox
Revises: 0019_celebration_birthday_source
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_fintech_sandbox"
down_revision = "0019_celebration_birthday_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "core_account_mappings",
        sa.Column("account_number", sa.String(length=10), nullable=True),
    )
    op.create_unique_constraint(
        "uq_core_account_mappings_account_number",
        "core_account_mappings",
        ["account_number"],
    )

    op.create_table(
        "wallet_fundings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("reference", sa.String(length=40), nullable=False),
        sa.Column("core_transaction_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount > 0", name="ck_wallet_fundings_positive_funding_amount"),
        sa.CheckConstraint("currency = 'NGN'", name="ck_wallet_fundings_funding_currency_ngn"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_wallet_fundings_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_wallet_fundings"),
        sa.UniqueConstraint("reference", name="uq_wallet_fundings_reference"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key_hash", name="uq_wallet_fundings_idempotency"
        ),
    )
    op.create_index(
        "ix_wallet_fundings_user_created",
        "wallet_fundings",
        ["user_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "bill_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("provider_code", sa.String(length=32), nullable=False),
        sa.Column("provider_name", sa.String(length=80), nullable=False),
        sa.Column("product_code", sa.String(length=48), nullable=False),
        sa.Column("product_name", sa.String(length=100), nullable=False),
        sa.Column("recipient_ref", sa.String(length=64), nullable=False),
        sa.Column("recipient_name", sa.String(length=120), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="SUCCEEDED", nullable=False),
        sa.Column("token_or_pin", sa.String(length=64), nullable=True),
        sa.Column("serial_number", sa.String(length=64), nullable=True),
        sa.Column("units", sa.String(length=32), nullable=True),
        sa.Column("reference", sa.String(length=40), nullable=False),
        sa.Column("core_transaction_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('electricity', 'education', 'airtime', 'data')",
            name="ck_bill_payments_valid_bill_category",
        ),
        sa.CheckConstraint("amount > 0", name="ck_bill_payments_positive_bill_amount"),
        sa.CheckConstraint("currency = 'NGN'", name="ck_bill_payments_bill_currency_ngn"),
        sa.CheckConstraint("status IN ('SUCCEEDED')", name="ck_bill_payments_valid_bill_status"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_bill_payments_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_bill_payments"),
        sa.UniqueConstraint("reference", name="uq_bill_payments_reference"),
        sa.UniqueConstraint("user_id", "idempotency_key_hash", name="uq_bill_payments_idempotency"),
    )
    op.create_index(
        "ix_bill_payments_user_created",
        "bill_payments",
        ["user_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organizer_user_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("venue", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=32), server_default="General", nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expected_attendance", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="PUBLISHED", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "expected_attendance >= 1", name="ck_events_positive_expected_attendance"
        ),
        sa.CheckConstraint(
            "status IN ('PUBLISHED', 'CANCELLED')", name="ck_events_valid_event_status"
        ),
        sa.ForeignKeyConstraint(
            ["organizer_user_id"],
            ["users.id"],
            name="fk_events_organizer_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_events"),
        sa.UniqueConstraint("code", name="uq_events_code"),
    )
    op.create_index(
        "ix_events_organizer_created", "events", ["organizer_user_id", "created_at"], unique=False
    )
    op.create_index("ix_events_starts_at", "events", ["starts_at"], unique=False)

    op.create_table(
        "event_ticket_tiers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=48), nullable=False),
        sa.Column("description", sa.String(length=200), server_default="", nullable=False),
        sa.Column("price_ngn", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("quantity_total", sa.Integer(), nullable=False),
        sa.Column("quantity_sold", sa.Integer(), server_default="0", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint("price_ngn >= 0", name="ck_event_ticket_tiers_nonnegative_tier_price"),
        sa.CheckConstraint(
            "quantity_total >= 1", name="ck_event_ticket_tiers_positive_tier_quantity"
        ),
        sa.CheckConstraint(
            "quantity_sold >= 0 AND quantity_sold <= quantity_total",
            name="ck_event_ticket_tiers_valid_tier_quantity_sold",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["events.id"],
            name="fk_event_ticket_tiers_event_id_events",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_event_ticket_tiers"),
    )
    op.create_index(
        "ix_event_tiers_event_sort",
        "event_ticket_tiers",
        ["event_id", "sort_order"],
        unique=False,
    )

    op.create_table(
        "event_tickets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("tier_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_user_id", sa.Uuid(), nullable=False),
        sa.Column("attendee_name", sa.String(length=120), nullable=False),
        sa.Column("ticket_code", sa.String(length=40), nullable=False),
        sa.Column("amount_ngn", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="VALID", nullable=False),
        sa.Column("core_detail_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=False),
        sa.Column("ticket_index", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_ngn >= 0", name="ck_event_tickets_nonnegative_ticket_amount"),
        sa.CheckConstraint("ticket_index >= 0", name="ck_event_tickets_nonnegative_ticket_index"),
        sa.CheckConstraint(
            "status IN ('VALID', 'CHECKED_IN')", name="ck_event_tickets_valid_ticket_status"
        ),
        sa.ForeignKeyConstraint(
            ["buyer_user_id"],
            ["users.id"],
            name="fk_event_tickets_buyer_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["events.id"], name="fk_event_tickets_event_id_events", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tier_id"],
            ["event_ticket_tiers.id"],
            name="fk_event_tickets_tier_id_event_ticket_tiers",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_event_tickets"),
        sa.UniqueConstraint("ticket_code", name="uq_event_tickets_ticket_code"),
        sa.UniqueConstraint(
            "buyer_user_id",
            "idempotency_key_hash",
            "ticket_index",
            name="uq_event_tickets_idempotency_index",
        ),
    )
    op.create_index(
        "ix_event_tickets_buyer_created",
        "event_tickets",
        ["buyer_user_id", "created_at"],
        unique=False,
    )
    op.create_index("ix_event_tickets_event", "event_tickets", ["event_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_event_tickets_event", table_name="event_tickets")
    op.drop_index("ix_event_tickets_buyer_created", table_name="event_tickets")
    op.drop_table("event_tickets")
    op.drop_index("ix_event_tiers_event_sort", table_name="event_ticket_tiers")
    op.drop_table("event_ticket_tiers")
    op.drop_index("ix_events_starts_at", table_name="events")
    op.drop_index("ix_events_organizer_created", table_name="events")
    op.drop_table("events")
    op.drop_index("ix_bill_payments_user_created", table_name="bill_payments")
    op.drop_table("bill_payments")
    op.drop_index("ix_wallet_fundings_user_created", table_name="wallet_fundings")
    op.drop_table("wallet_fundings")
    op.drop_constraint(
        "uq_core_account_mappings_account_number",
        "core_account_mappings",
        type_="unique",
    )
    op.drop_column("core_account_mappings", "account_number")
