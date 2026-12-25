"""Add event expiry presets, sub-wallet columns, web checkout sessions, and withdrawals.

Revision ID: 0021_event_subwallet_checkout
Revises: 0020_fintech_sandbox
Create Date: 2026-12-26 00:45:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_event_subwallet_checkout"
down_revision: str | Sequence[str] | None = "0020_fintech_sandbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "events",
        sa.Column("expiry_option", sa.String(length=16), server_default="1_month", nullable=False),
    )
    op.add_column(
        "events",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("subwallet_core_account_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "events",
        sa.Column("subwallet_account_number", sa.String(length=10), nullable=True),
    )
    op.create_check_constraint(
        "ck_events_valid_event_expiry_option",
        "events",
        "expiry_option IN ('2_weeks', '3_weeks', '1_month', '2_months')",
    )
    op.create_unique_constraint(
        "uq_events_subwallet_core_account_id", "events", ["subwallet_core_account_id"]
    )
    op.create_unique_constraint(
        "uq_events_subwallet_account_number", "events", ["subwallet_account_number"]
    )

    op.create_table(
        "event_checkout_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("checkout_code", sa.String(length=32), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("tier_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("attendee_name", sa.String(length=120), nullable=False),
        sa.Column("buyer_contact", sa.String(length=120), nullable=False),
        sa.Column("amount_ngn", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("payment_account_number", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="PENDING", nullable=False),
        sa.Column("core_transaction_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "quantity >= 1 AND quantity <= 10",
            name="ck_event_checkout_sessions_valid_checkout_quantity",
        ),
        sa.CheckConstraint(
            "amount_ngn >= 0", name="ck_event_checkout_sessions_nonnegative_checkout_amount"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'EXPIRED')",
            name="ck_event_checkout_sessions_valid_checkout_status",
        ),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tier_id"], ["event_ticket_tiers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("checkout_code"),
    )
    op.create_index(
        "ix_event_checkout_event_created",
        "event_checkout_sessions",
        ["event_id", "created_at"],
    )

    op.alter_column("event_tickets", "buyer_user_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column(
        "event_tickets",
        sa.Column("buyer_contact", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "event_tickets",
        sa.Column("checkout_session_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_event_tickets_checkout_session_id_event_checkout_sessions",
        "event_tickets",
        "event_checkout_sessions",
        ["checkout_session_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_event_tickets_checkout_index",
        "event_tickets",
        ["checkout_session_id", "ticket_index"],
    )

    op.create_table(
        "event_withdrawals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("organizer_user_id", sa.Uuid(), nullable=False),
        sa.Column("amount_ngn", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("reference", sa.String(length=40), nullable=False),
        sa.Column("core_detail_id", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "amount_ngn > 0", name="ck_event_withdrawals_positive_event_withdrawal_amount"
        ),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organizer_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference"),
        sa.UniqueConstraint(
            "event_id", "idempotency_key_hash", name="uq_event_withdrawals_event_idempotency"
        ),
    )
    op.create_index(
        "ix_event_withdrawals_organizer_created",
        "event_withdrawals",
        ["organizer_user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_event_withdrawals_organizer_created", table_name="event_withdrawals")
    op.drop_table("event_withdrawals")
    op.drop_constraint("uq_event_tickets_checkout_index", "event_tickets", type_="unique")
    op.drop_constraint(
        "fk_event_tickets_checkout_session_id_event_checkout_sessions",
        "event_tickets",
        type_="foreignkey",
    )
    op.drop_column("event_tickets", "checkout_session_id")
    op.drop_column("event_tickets", "buyer_contact")
    op.alter_column("event_tickets", "buyer_user_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index("ix_event_checkout_event_created", table_name="event_checkout_sessions")
    op.drop_table("event_checkout_sessions")
    op.drop_constraint("uq_events_subwallet_account_number", "events", type_="unique")
    op.drop_constraint("uq_events_subwallet_core_account_id", "events", type_="unique")
    op.drop_constraint("ck_events_valid_event_expiry_option", "events", type_="check")
    op.drop_column("events", "subwallet_account_number")
    op.drop_column("events", "subwallet_core_account_id")
    op.drop_column("events", "expires_at")
    op.drop_column("events", "expiry_option")
