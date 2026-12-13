"""Add a separate local operations identity and audited duty grants."""

import sqlalchemy as sa
from alembic import op

revision = "0012_operations_identity"
down_revision = "0011_transfer_receipt_recovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_users_valid_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_valid_role", "users", "role IN ('customer', 'admin', 'operations')"
    )
    op.create_table(
        "operations_grants",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("duty", sa.String(length=20), nullable=False),
        sa.Column(
            "granted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "duty IN ('case_maker', 'case_checker')", name="ck_operations_grants_valid_duty"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_operations_grants_user_id_users",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_operations_grants"),
    )
    op.create_table(
        "operations_grant_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=10), nullable=False),
        sa.Column("duty", sa.String(length=20), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "action IN ('granted', 'revoked')", name="ck_operations_grant_audit_valid_action"
        ),
        sa.CheckConstraint(
            "duty IN ('case_maker', 'case_checker')", name="ck_operations_grant_audit_valid_duty"
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_operations_grant_audit_subject_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_operations_grant_audit"),
    )
    op.create_table(
        "operations_access_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("action = 'case_list'", name="ck_operations_access_audit_valid_action"),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_operations_access_audit_actor_id_users",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_operations_access_audit"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM users WHERE role = 'operations'")):
        raise RuntimeError("Revoke and remove operations principals before downgrading")
    op.drop_table("operations_access_audit")
    op.drop_table("operations_grant_audit")
    op.drop_table("operations_grants")
    op.drop_constraint("ck_users_valid_role", "users", type_="check")
    op.create_check_constraint("ck_users_valid_role", "users", "role IN ('customer', 'admin')")
