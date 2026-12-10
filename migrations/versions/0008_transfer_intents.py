"""Durable idempotent transfer intents (no execution state)."""

import sqlalchemy as sa
from alembic import op

revision = "0008_transfer_intents"
down_revision = "0007_internal_beneficiaries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transfer_workflows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sender_user_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_user_id", sa.Uuid(), nullable=False),
        sa.Column("beneficiary_id", sa.Uuid(), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("core_operation_key", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=24), server_default="CREATED", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "state = 'CREATED'",
            name="ck_transfer_workflows_valid_intent_state",
        ),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999999999.99",
            name="ck_transfer_workflows_positive_amount",
        ),
        sa.CheckConstraint("currency = 'NGN'", name="ck_transfer_workflows_ngn_only"),
        sa.CheckConstraint(
            "length(idempotency_key_hash) = 64",
            name="ck_transfer_workflows_valid_key_hash",
        ),
        sa.CheckConstraint(
            "length(request_fingerprint) = 64",
            name="ck_transfer_workflows_valid_fingerprint",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_transfer_workflows_positive_revision"),
        sa.ForeignKeyConstraint(
            ["sender_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_transfer_sender_user",
        ),
        sa.ForeignKeyConstraint(
            ["beneficiary_id"],
            ["beneficiaries.id"],
            ondelete="SET NULL",
            name="fk_transfer_beneficiary",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_transfer_workflows"),
        sa.UniqueConstraint("core_operation_key", name="uq_transfer_core_operation_key"),
        sa.UniqueConstraint(
            "sender_user_id", "idempotency_key_hash", name="uq_transfer_sender_idempotency"
        ),
    )
    op.create_index(
        "ix_transfer_workflows_sender_created",
        "transfer_workflows",
        ["sender_user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_transfer_workflows_sender_created", table_name="transfer_workflows")
    op.drop_table("transfer_workflows")
