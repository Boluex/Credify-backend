"""Create local-only configuration without displaying secrets or replacing a file."""

import os
import secrets
from pathlib import Path

target = Path(__file__).resolve().parents[1] / ".env"
password = secrets.token_hex(24)
content = f"""CREDIFY_ENVIRONMENT=development
CREDIFY_DATABASE_URL=postgresql+psycopg://credify:{password}@127.0.0.1:55432/credify_app
CREDIFY_REDIS_URL=redis://127.0.0.1:56379/0
CREDIFY_CORS_ORIGINS=[]
CREDIFY_LOG_LEVEL=INFO
POSTGRES_USER=credify
POSTGRES_PASSWORD={password}
POSTGRES_DB=credify_app
"""
try:
    descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as file:
        file.write(content)
except FileExistsError:
    print("Existing backend/.env retained.")
else:
    print("Created backend/.env with generated local credentials (permissions 0600).")
