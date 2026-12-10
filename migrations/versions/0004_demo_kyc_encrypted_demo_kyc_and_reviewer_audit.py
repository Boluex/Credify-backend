"""encrypted demo KYC and reviewer audit

Revision ID: 0004_demo_kyc
Revises: 0003_refresh_devices
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_demo_kyc"
down_revision = "0003_refresh_devices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kyc_submissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=40), server_default="SUBMITTED", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("encrypted_payload", sa.LargeBinary(), nullable=True),
        sa.Column("identifier_last4", sa.String(length=4), nullable=True),
        sa.Column("consent_version", sa.String(length=50), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason_code", sa.String(length=40), nullable=True),
        sa.CheckConstraint("kind IN ('bvn', 'nin')", name=op.f("ck_kyc_submissions_valid_kind")),
        sa.CheckConstraint(
            "status IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO', "
            "'REJECTED', 'WITHDRAWN', 'EXPIRED')",
            name=op.f("ck_kyc_submissions_valid_status"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO') "
            "OR encrypted_payload IS NOT NULL",
            name=op.f("ck_kyc_submissions_active_requires_data"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('WITHDRAWN', 'EXPIRED') OR encrypted_payload IS NULL",
            name=op.f("ck_kyc_submissions_erased_status_requires_purge"),
        ),
        sa.CheckConstraint(
            "(encrypted_payload IS NULL AND identifier_last4 IS NULL AND purged_at IS NOT NULL) OR "
            "(encrypted_payload IS NOT NULL AND identifier_last4 IS NOT NULL "
            "AND purged_at IS NULL)",
            name=op.f("ck_kyc_submissions_consistent_protected_data"),
        ),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_kyc_submissions_positive_revision")),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            name=op.f("fk_kyc_submissions_reviewer_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_kyc_submissions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kyc_submissions")),
    )
    op.create_index(
        "ix_kyc_submissions_retention",
        "kyc_submissions",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("purged_at IS NULL"),
    )
    op.create_index(
        op.f("ix_kyc_submissions_user_id"), "kyc_submissions", ["user_id"], unique=False
    )
    op.create_index(
        "uq_kyc_submissions_active_kind",
        "kyc_submissions",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO')"
        ),
    )
    op.create_table(
        "security_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column(
            "actor_type", sa.String(length=20), server_default="local_operator", nullable=False
        ),
        sa.Column("before_role", sa.String(length=20), nullable=False),
        sa.Column("after_role", sa.String(length=20), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('admin_role_granted', 'admin_role_revoked')",
            name=op.f("ck_security_audit_valid_action"),
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["users.id"],
            name=op.f("fk_security_audit_subject_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security_audit")),
    )
    op.create_table(
        "kyc_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("submission_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("submission_revision", sa.Integer(), nullable=False),
        sa.Column("status_before", sa.String(length=40), nullable=True),
        sa.Column("status_after", sa.String(length=40), nullable=False),
        sa.Column("reason_code", sa.String(length=40), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            name=op.f("fk_kyc_audit_actor_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["kyc_submissions.id"],
            name=op.f("fk_kyc_audit_submission_id_kyc_submissions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kyc_audit")),
    )
    op.create_index(
        op.f("ix_kyc_audit_submission_id"), "kyc_audit", ["submission_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_kyc_audit_submission_id"), table_name="kyc_audit")
    op.drop_table("kyc_audit")
    op.drop_table("security_audit")
    op.drop_index(
        "uq_kyc_submissions_active_kind",
        table_name="kyc_submissions",
        postgresql_where=sa.text(
            "status IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO')"
        ),
    )
    op.drop_index(op.f("ix_kyc_submissions_user_id"), table_name="kyc_submissions")
    op.drop_index(
        "ix_kyc_submissions_retention",
        table_name="kyc_submissions",
        postgresql_where=sa.text("purged_at IS NULL"),
    )
    op.drop_table("kyc_submissions")
