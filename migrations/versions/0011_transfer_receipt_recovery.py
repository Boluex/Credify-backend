"""Keep unverified Core receipt references for read-only recovery."""

import sqlalchemy as sa
from alembic import op

revision = "0011_transfer_receipt_recovery"
down_revision = "0010_transfer_execution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transfer_workflows", sa.Column("core_candidate_detail_id", sa.BigInteger(), nullable=True)
    )
    op.add_column(
        "transfer_workflows", sa.Column("core_candidate_command_id", sa.BigInteger(), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_valid_candidate_detail_id"),
        "transfer_workflows",
        "core_candidate_detail_id IS NULL OR "
        "(core_candidate_detail_id > 0 AND state = 'OUTCOME_UNKNOWN')",
    )
    op.create_check_constraint(
        op.f("ck_transfer_workflows_valid_candidate_command_id"),
        "transfer_workflows",
        "core_candidate_command_id IS NULL OR "
        "(core_candidate_command_id > 0 AND core_candidate_detail_id IS NOT NULL)",
    )
    op.create_unique_constraint(
        "uq_transfer_core_candidate_detail_id",
        "transfer_workflows",
        ["core_candidate_detail_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_transfer_core_candidate_detail_id", "transfer_workflows", type_="unique")
    op.drop_constraint(
        op.f("ck_transfer_workflows_valid_candidate_command_id"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_transfer_workflows_valid_candidate_detail_id"),
        "transfer_workflows",
        type_="check",
    )
    op.drop_column("transfer_workflows", "core_candidate_command_id")
    op.drop_column("transfer_workflows", "core_candidate_detail_id")
