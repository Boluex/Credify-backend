"""Durable core ownership mappings and onboarding recovery intent."""

import sqlalchemy as sa
from alembic import op

revision = "0006_core_onboarding"
down_revision = "0005_demo_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "core_customer_mappings",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant", sa.String(length=50), nullable=False),
        sa.Column("core_client_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.Uuid(), nullable=False),
        sa.Column("office_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "core_client_id > 0", name="ck_core_customer_mappings_positive_core_client_id"
        ),
        sa.CheckConstraint("office_id > 0", name="ck_core_customer_mappings_positive_office_id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("user_id", "core_client_id", name="uq_core_customer_user_client"),
        sa.UniqueConstraint("tenant", "core_client_id", name="uq_core_customer_tenant_client"),
        sa.UniqueConstraint("tenant", "external_id", name="uq_core_customer_tenant_external"),
        sa.UniqueConstraint(
            "tenant", "user_id", "core_client_id", name="uq_core_customer_tenant_owner_client"
        ),
        sa.UniqueConstraint("external_id", name="uq_core_customer_mappings_external_id"),
    )
    op.create_table(
        "core_account_mappings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant", sa.String(length=50), nullable=False),
        sa.Column("core_client_id", sa.Integer(), nullable=False),
        sa.Column("core_account_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=30), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="NGN", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "core_account_id > 0", name="ck_core_account_mappings_positive_core_account_id"
        ),
        sa.CheckConstraint(
            "core_client_id > 0", name="ck_core_account_mappings_positive_core_client_id"
        ),
        sa.CheckConstraint("product_id > 0", name="ck_core_account_mappings_positive_product_id"),
        sa.CheckConstraint(
            "purpose IN ('primary_wallet')", name="ck_core_account_mappings_valid_account_purpose"
        ),
        sa.CheckConstraint("currency = 'NGN'", name="ck_core_account_mappings_demo_currency_ngn"),
        sa.ForeignKeyConstraint(
            ["tenant", "user_id", "core_client_id"],
            [
                "core_customer_mappings.tenant",
                "core_customer_mappings.user_id",
                "core_customer_mappings.core_client_id",
            ],
            ondelete="CASCADE",
            name="fk_core_account_owned_client",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant", "core_account_id", name="uq_core_account_tenant_account"),
        sa.UniqueConstraint("tenant", "external_id", name="uq_core_account_tenant_external"),
        sa.UniqueConstraint("user_id", "purpose", name="uq_core_account_user_purpose"),
        sa.UniqueConstraint("external_id", name="uq_core_account_mappings_external_id"),
    )
    op.create_table(
        "core_onboarding",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("tenant", sa.String(length=50), nullable=False),
        sa.Column("office_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("submitted_on", sa.Date(), nullable=False),
        sa.Column("client_external_id", sa.Uuid(), nullable=False),
        sa.Column("account_external_id", sa.Uuid(), nullable=False),
        sa.Column("client_operation_key", sa.Uuid(), nullable=False),
        sa.Column("account_operation_key", sa.Uuid(), nullable=False),
        sa.Column("approve_operation_key", sa.Uuid(), nullable=False),
        sa.Column("activate_operation_key", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=32), server_default="NEW", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("last_error_code", sa.String(length=64)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "state IN ('NEW', 'CLIENT_CREATING', 'CLIENT_UNKNOWN', 'CLIENT_MAPPED', "
            "'ACCOUNT_CREATING', 'ACCOUNT_UNKNOWN', 'ACCOUNT_PENDING_APPROVAL', "
            "'ACCOUNT_APPROVING', 'ACCOUNT_APPROVAL_UNKNOWN', 'ACCOUNT_ACTIVATING', "
            "'ACCOUNT_ACTIVATION_UNKNOWN', 'READY', 'MANUAL_REVIEW')",
            name="ck_core_onboarding_valid_state",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_core_onboarding_positive_revision"),
        sa.CheckConstraint(
            "office_id > 0 AND product_id > 0", name="ck_core_onboarding_positive_configuration_ids"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
        sa.UniqueConstraint("tenant", "client_external_id", name="uq_onboarding_client_external"),
        sa.UniqueConstraint("tenant", "account_external_id", name="uq_onboarding_account_external"),
        sa.UniqueConstraint("client_operation_key", name="uq_onboarding_client_operation"),
        sa.UniqueConstraint("account_operation_key", name="uq_onboarding_account_operation"),
        sa.UniqueConstraint("approve_operation_key", name="uq_onboarding_approve_operation"),
        sa.UniqueConstraint("activate_operation_key", name="uq_onboarding_activate_operation"),
    )


def downgrade() -> None:
    op.drop_table("core_onboarding")
    op.drop_table("core_account_mappings")
    op.drop_table("core_customer_mappings")
