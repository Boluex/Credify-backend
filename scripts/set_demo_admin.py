"""Grant/revoke an existing synthetic local customer's demo reviewer role."""

import argparse
from uuid import UUID

from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.database.session import build_engine, build_session_factory
from app.modules.identity.administration import change_demo_admin_role

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("user_id", type=UUID)
actions = parser.add_mutually_exclusive_group(required=True)
actions.add_argument("--grant", action="store_true")
actions.add_argument("--revoke", action="store_true")
args = parser.parse_args()
settings = Settings()
url = make_url(settings.database_url.get_secret_value())
if (
    settings.environment == "production"
    or url.host not in {"localhost", "127.0.0.1"}
    or url.database not in {"credify_app", "credify_test"}
):
    raise SystemExit(
        "This operator helper is restricted to the dedicated local development/test database."
    )
engine = build_engine(settings)
try:
    with build_session_factory(engine)() as session:
        changed = change_demo_admin_role(session, args.user_id, grant=args.grant)
    print(
        "Demo role changed, audit committed and existing sessions revoked. Sign in again."
        if changed
        else "Role already matches; no change made."
    )
except (ApplicationError, SQLAlchemyError) as exc:
    raise SystemExit(
        f"Demo role operation failed ({type(exc).__name__}); no customer data displayed."
    ) from None
finally:
    engine.dispose()
