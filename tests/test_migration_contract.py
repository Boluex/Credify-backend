from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.database.revision import SCHEMA_REVISION


def test_readiness_revision_matches_single_migration_head():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    assert ScriptDirectory.from_config(config).get_heads() == [SCHEMA_REVISION]
