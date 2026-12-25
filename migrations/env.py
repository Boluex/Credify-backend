from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import Settings
from app.database import models  # noqa: F401
from app.database.base import Base
from app.modules.accounts import models as account_models  # noqa: F401
from app.modules.beneficiaries import models as beneficiary_models  # noqa: F401
from app.modules.bills import models as bill_models  # noqa: F401
from app.modules.celebrations import models as celebration_models  # noqa: F401
from app.modules.events import models as event_models  # noqa: F401
from app.modules.identity import models as identity_models  # noqa: F401
from app.modules.kyc import models as kyc_models  # noqa: F401
from app.modules.liveness import models as liveness_models  # noqa: F401
from app.modules.shield import models as shield_models  # noqa: F401
from app.modules.tiers import models as tiers_models  # noqa: F401
from app.modules.transfers import models as transfer_models  # noqa: F401

config = context.config
target_metadata = Base.metadata


def database_url() -> str:
    # Programmatic override is used only by guarded integration tests.
    return config.attributes.get("database_url") or Settings().database_url.get_secret_value()


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool, hide_parameters=True)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=target_metadata, compare_type=True
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
