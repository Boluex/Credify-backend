"""Print a read-only, local-only summary of unresolved transfer workflows."""

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from uuid import UUID

from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.database.session import build_engine, build_session_factory
from app.modules.transfers.operations import list_unknown_transfer_cases

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--limit", type=int, default=50, choices=range(1, 101))
args = parser.parse_args()

settings = Settings()
url = make_url(settings.database_url.get_secret_value())
if (
    settings.environment != "development"
    or url.host not in {"localhost", "127.0.0.1"}
    or url.database != "credify_app"
):
    raise SystemExit(
        "This read-only report is restricted to the dedicated local development database."
    )


def json_value(value: object) -> object:
    if isinstance(value, (datetime, UUID)):
        return value.isoformat() if isinstance(value, datetime) else str(value)
    return value


engine = build_engine(settings)
try:
    with build_session_factory(engine)() as session:
        cases = list_unknown_transfer_cases(session, limit=args.limit)
    print(json.dumps([asdict(case) for case in cases], default=json_value, indent=2))
except SQLAlchemyError:
    raise SystemExit("Unable to read local transfer diagnostics; no data was changed.") from None
finally:
    engine.dispose()
