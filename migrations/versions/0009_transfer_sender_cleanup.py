"""Cascade delete pre-execution intents with their sender."""

from alembic import op

revision = "0009_transfer_sender_cleanup"
down_revision = "0008_transfer_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("fk_transfer_sender_user", "transfer_workflows", type_="foreignkey")
    op.create_foreign_key(
        "fk_transfer_sender_user",
        "transfer_workflows",
        "users",
        ["sender_user_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_transfer_sender_user", "transfer_workflows", type_="foreignkey")
    op.create_foreign_key(
        "fk_transfer_sender_user",
        "transfer_workflows",
        "users",
        ["sender_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
