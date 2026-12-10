"""Prepare private local demo KYC keys without displaying or discarding keys."""

import argparse
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import dotenv_values, set_key

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--enable", action="store_true", help="Explicitly enable synthetic demo collection"
)
parser.add_argument(
    "--rotate-primary", action="store_true", help="Prepend a new key, retaining old decryption keys"
)
args = parser.parse_args()
path = Path(__file__).resolve().parents[1] / ".env"
if not path.is_file():
    raise SystemExit("Run init_local_env.py first.")
if os.environ.get("CREDIFY_KYC_ENCRYPTION_KEYS") is not None:
    raise SystemExit(
        "KYC keys are managed by the process environment; this helper will not override them."
    )
try:
    raw = dotenv_values(path).get("CREDIFY_KYC_ENCRYPTION_KEYS")
    keys = json.loads(raw) if raw else []
    if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
        raise ValueError("Invalid key list")
    for key in keys:
        Fernet(key.encode("ascii"))
except (ValueError, UnicodeEncodeError):
    raise SystemExit(
        "Existing KYC key configuration is invalid; no values displayed or replaced."
    ) from None
if args.rotate_primary and not keys:
    raise SystemExit("Initialize the first key before preparing rotation.")
if not keys or args.rotate_primary:
    keys.insert(0, Fernet.generate_key().decode("ascii"))
    set_key(str(path), "CREDIFY_KYC_ENCRYPTION_KEYS", json.dumps(keys), quote_mode="never")
    print("Saved generated KYC key material; existing decryption keys retained.")
else:
    print("Existing KYC keys retained unchanged.")
if args.enable:
    set_key(str(path), "CREDIFY_KYC_ENABLED", "true", quote_mode="never")
    print("Synthetic demo collection enabled in local configuration.")
path.chmod(0o600)
print("Restart the local API to load configuration. No secrets displayed.")
