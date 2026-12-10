"""Rotating refresh credentials, owned devices and session management."""

import sqlalchemy as sa
from alembic import op

revision = "0003_refresh_devices"
down_revision = "0002_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("platform", sa.String(10), nullable=False),
        sa.Column("is_trusted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("id", "user_id", name="uq_devices_id_user_id"),
        sa.CheckConstraint(
            "platform IN ('android', 'ios', 'web', 'other')", name="ck_devices_valid_platform"
        ),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"])
    op.add_column("auth_sessions", sa.Column("device_id", sa.Uuid()))
    op.add_column("auth_sessions", sa.Column("refresh_expires_at", sa.DateTime(timezone=True)))
    op.create_foreign_key(
        "fk_auth_sessions_device_id_devices",
        "auth_sessions",
        "devices",
        ["device_id", "user_id"],
        ["id", "user_id"],
        ondelete="CASCADE",
    )
    op.create_table(
        "refresh_credentials",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("auth_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_refresh_credentials_session_id", "refresh_credentials", ["session_id"])
    op.create_index(
        "uq_refresh_credentials_current",
        "refresh_credentials",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text("consumed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_refresh_credentials_current", table_name="refresh_credentials")
    op.drop_index("ix_refresh_credentials_session_id", table_name="refresh_credentials")
    op.drop_table("refresh_credentials")
    op.drop_constraint("fk_auth_sessions_device_id_devices", "auth_sessions", type_="foreignkey")
    op.drop_column("auth_sessions", "refresh_expires_at")
    op.drop_column("auth_sessions", "device_id")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")
