"""Track whether a reminder birthday was entered manually or copied from KYC."""

import sqlalchemy as sa
from alembic import op

revision = "0019_celebration_birthday_source"
down_revision = "0018_celebration_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("celebration_preferences", sa.Column("birthday_source", sa.String(10)))
    op.execute(
        "UPDATE celebration_preferences SET birthday_source = 'kyc' "
        "WHERE birthday_month IS NOT NULL"
    )
    op.create_check_constraint(
        "ck_celebration_preferences_birthday_source_valid",
        "celebration_preferences",
        "birthday_source IN ('manual', 'kyc') OR birthday_source IS NULL",
    )
    op.create_check_constraint(
        "ck_celebration_preferences_birthday_source_with_date",
        "celebration_preferences",
        "(birthday_source IS NULL) = (birthday_month IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_celebration_preferences_ck_celebration_preferences_birthday_source_with_date"),
        "celebration_preferences",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_celebration_preferences_ck_celebration_preferences_birthday_source_valid"),
        "celebration_preferences",
        type_="check",
    )
    op.drop_column("celebration_preferences", "birthday_source")
