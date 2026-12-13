"""Grant or revoke one local synthetic operations duty for a user UUID."""

import argparse
from uuid import UUID

from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.database.session import build_engine, build_session_factory
from app.modules.identity.operations import change_operations_grant

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("user_id", type=UUID)
actions = parser.add_mutually_exclusive_group(required=True)
actions.add_argument("--grant-maker", action="store_true")
actions.add_argument("--grant-checker", action="store_true")
actions.add_argument("--revoke", action="store_true")
args = parser.parse_args()
settings = Settings()
url = make_url(settings.database_url.get_secret_value())
if (
    settings.environment != "development"
    or url.host not in {"localhost", "127.0.0.1"}
    or url.database != "credify_app"
):
    raise SystemExit("This grant helper is restricted to the dedicated local development database.")

duty = "case_maker" if args.grant_maker else "case_checker" if args.grant_checker else None
engine = build_engine(settings)
try:
    with build_session_factory(engine)() as session:
        changed = change_operations_grant(session, args.user_id, duty=duty)
    print(
        "Operations duty changed, audit committed and sessions revoked. Sign in again."
        if changed
        else "Operations duty already matches; no change made."
    )
except (ApplicationError, SQLAlchemyError) as exc:
    raise SystemExit(
        f"Operations grant failed ({type(exc).__name__}); no user data displayed."
    ) from None
finally:
    engine.dispose()
