"""Persist single-operation transfer execution claims and recovery evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_transfer_execution"
down_revision = "0009_transfer_sender_cleanup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_transfer_workflows_ck_transfer_workflows_valid_intent_state"),
        "transfer_workflows",
    )
    op.add_column(
        "transfer_workflows",
        sa.Column("core_request_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "transfer_workflows", sa.Column("core_request_fingerprint", sa.String(64), nullable=True)
    )
    op.add_column("transfer_workflows", sa.Column("core_detail_id", sa.BigInteger(), nullable=True))
    op.add_column(
        "transfer_workflows", sa.Column("core_command_id", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "transfer_workflows",
        sa.Column("first_submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transfer_workflows",
        sa.Column("last_submitted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transfer_workflows",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "transfer_workflows", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("transfer_workflows", sa.Column("last_error_code", sa.String(64), nullable=True))
    op.create_check_constraint(
        op.f("ck_transfer_workflows_valid_state"),
        "transfer_workflows",
        "state IN ('CREATED', 'SUBMITTING', 'OUTCOME_UNKNOWN', 'SUCCEEDED', 'REJECTED')",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_consistent_dispatch_snapshot"),
        "transfer_workflows",
        "(state = 'CREATED' AND core_request_snapshot IS NULL "
        "AND core_request_fingerprint IS NULL AND first_submitted_at IS NULL "
        "AND last_submitted_at IS NULL AND completed_at IS NULL AND core_detail_id IS NULL) "
        "OR (state <> 'CREATED' AND core_request_snapshot IS NOT NULL "
        "AND jsonb_typeof(core_request_snapshot) = 'object' "
        "AND length(core_request_fingerprint) = 64 AND first_submitted_at IS NOT NULL "
        "AND last_submitted_at IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_consistent_execution_lease"),
        "transfer_workflows",
        "(state = 'SUBMITTING' AND lease_expires_at IS NOT NULL) "
        "OR (state <> 'SUBMITTING' AND lease_expires_at IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_consistent_core_success"),
        "transfer_workflows",
        "(state = 'SUCCEEDED' AND core_detail_id IS NOT NULL AND core_detail_id > 0 "
        "AND completed_at IS NOT NULL) "
        "OR (state <> 'SUCCEEDED' AND core_detail_id IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_consistent_completion_time"),
        "transfer_workflows",
        "(state IN ('SUCCEEDED', 'REJECTED') AND completed_at IS NOT NULL) "
        "OR (state NOT IN ('SUCCEEDED', 'REJECTED') AND completed_at IS NULL)",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_positive_core_command_id"),
        "transfer_workflows",
        "core_command_id IS NULL OR core_command_id > 0",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_valid_core_request_fingerprint"),
        "transfer_workflows",
        "core_request_fingerprint IS NULL OR length(core_request_fingerprint) = 64",
    )
    op.create_unique_constraint(
        "uq_transfer_core_detail_id", "transfer_workflows", ["core_detail_id"]
    )
    op.create_unique_constraint(
        "uq_transfer_core_command_id", "transfer_workflows", ["core_command_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_transfer_core_command_id", "transfer_workflows", type_="unique")
    op.drop_constraint("uq_transfer_core_detail_id", "transfer_workflows", type_="unique")
    op.drop_constraint(
        op.f("ck_transfer_workflows_valid_core_request_fingerprint"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_positive_core_command_id"), "transfer_workflows", type_="check"
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_consistent_completion_time"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_consistent_core_success"), "transfer_workflows", type_="check"
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_consistent_execution_lease"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_consistent_dispatch_snapshot"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_valid_state"), "transfer_workflows", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_ck_transfer_workflows_valid_intent_state"),
        "transfer_workflows",
        "state = 'CREATED'",
    )
    for column in (
        "last_error_code",
        "completed_at",
        "lease_expires_at",
        "last_submitted_at",
        "first_submitted_at",
        "core_command_id",
        "core_detail_id",
        "core_request_fingerprint",
        "core_request_snapshot",
    ):
        op.drop_column("transfer_workflows", column)
