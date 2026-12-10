"""Explicit local maintenance for retained synthetic KYC data."""

import argparse

from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.database.session import build_engine, build_session_factory
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.maintenance import purge_expired, rotate_keys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("operation", choices=["purge-expired", "rotate-keys"])
parser.add_argument(
    "--batch-size", type=int, default=100, choices=range(1, 1001), metavar="1..1000"
)
args = parser.parse_args()
settings = Settings(kyc_enabled=False) if args.operation == "purge-expired" else Settings()
engine = build_engine(settings)
factory = build_session_factory(engine)
total = 0
try:
    if args.operation == "purge-expired":
        while True:
            with factory() as session:
                count = purge_expired(session, args.batch_size)
            total += count
            if count < args.batch_size:
                break
        print(f"Expired KYC records purged: {total}")
    else:
        cipher = KycCipher(settings.kyc_encryption_keys) if settings.kyc_encryption_keys else None
        cursor = None
        while True:
            with factory() as session:
                scanned, changed, cursor = rotate_keys(session, cipher, args.batch_size, cursor)
            total += changed
            if scanned < args.batch_size:
                break
        print(f"Retained KYC records re-encrypted: {total}")
except (ApplicationError, SQLAlchemyError) as exc:
    raise SystemExit(
        f"KYC maintenance stopped ({type(exc).__name__}); completed batches remain committed."
    ) from None
finally:
    engine.dispose()
