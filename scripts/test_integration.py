"""Create only credify_test, then run integration tests; never print credentials."""

import os
import subprocess
import sys

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from app.core.config import Settings

settings = Settings()
app_url = make_url(settings.database_url.get_secret_value())
if app_url.database != "credify_app" or app_url.host not in {"127.0.0.1", "localhost"}:
    sys.exit("This helper supports only the dedicated local credify_app database.")

test_url = app_url.set(database="credify_test")
maintenance_url = app_url.set(drivername="postgresql", database="postgres")
with psycopg.connect(
    maintenance_url.render_as_string(hide_password=False), autocommit=True, connect_timeout=2
) as connection:
    exists = connection.execute(
        "SELECT 1 FROM pg_database WHERE datname = %s", ("credify_test",)
    ).fetchone()
    if not exists:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier("credify_test")))

env = {
    **os.environ,
    "CREDIFY_TEST_DATABASE_URL": test_url.render_as_string(hide_password=False),
    "CREDIFY_TEST_REDIS_URL": settings.redis_url.get_secret_value(),
}
result = subprocess.run(
    ["uv", "run", "--locked", "pytest", "-m", "integration", *sys.argv[1:]], env=env, check=False
)
sys.exit(result.returncode)
