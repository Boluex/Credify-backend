"""demo tier audit and outgoing limit reservations

Revision ID: 0005_demo_limits
Revises: 0004_demo_kyc
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_demo_limits"
down_revision = "0004_demo_kyc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "limit_reservations",
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("policy_digest", sa.String(length=64), nullable=False),
        sa.Column("reserved_on", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=10), nullable=False),
        sa.Column("resolved_on", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(state IN ('RESERVED', 'UNKNOWN') AND resolved_on IS NULL) OR "
            "(state IN ('COMMITTED', 'RELEASED') AND resolved_on IS NOT NULL)",
            name=op.f("ck_limit_reservations_consistent_resolution"),
        ),
        sa.CheckConstraint("currency = 'NGN'", name=op.f("ck_limit_reservations_ngn_only")),
        sa.CheckConstraint(
            "state IN ('RESERVED', 'UNKNOWN', 'COMMITTED', 'RELEASED')",
            name=op.f("ck_limit_reservations_valid_state"),
        ),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999999999.99",
            name=op.f("ck_limit_reservations_positive_amount"),
        ),
        sa.CheckConstraint("tier BETWEEN 1 AND 3", name=op.f("ck_limit_reservations_valid_tier")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_limit_reservations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workflow_id", name=op.f("pk_limit_reservations")),
    )
    op.create_index(
        "ix_limit_reservations_user_day",
        "limit_reservations",
        ["user_id", "reserved_on"],
        unique=False,
    )
    op.create_table(
        "tier_assignment_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("before_tier", sa.Integer(), nullable=False),
        sa.Column("after_tier", sa.Integer(), nullable=False),
        sa.Column("policy_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "after_tier BETWEEN 0 AND 3", name=op.f("ck_tier_assignment_audit_valid_after_tier")
        ),
        sa.CheckConstraint(
            "before_tier BETWEEN 0 AND 3", name=op.f("ck_tier_assignment_audit_valid_before_tier")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_tier_assignment_audit_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tier_assignment_audit")),
    )
    op.create_index(
        op.f("ix_tier_assignment_audit_user_id"), "tier_assignment_audit", ["user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_tier_assignment_audit_user_id"), table_name="tier_assignment_audit")
    op.drop_table("tier_assignment_audit")
    op.drop_index("ix_limit_reservations_user_day", table_name="limit_reservations")
    op.drop_table("limit_reservations")
