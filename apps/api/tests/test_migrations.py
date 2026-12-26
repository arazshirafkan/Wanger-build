import importlib.util
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from alembic import command
from wanger.core.config import get_settings
from wanger.models import TENANT_TABLES, Base


@pytest.fixture
def scratch():
    server = get_settings().database_url.rsplit("/", 1)[0]
    name = f"wanger_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(f"{server.replace('+psycopg', '')}/postgres", autocommit=True) as c:
        c.execute(f'create database "{name}"')
        yield f"{server}/{name}"
        c.execute(f'drop database "{name}" with (force)')


def test_migrations_match_models_and_reverse(scratch):
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", scratch)
    command.upgrade(config, "head")
    engine = create_engine(scratch)
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    command.downgrade(config, "base")
    with engine.connect() as c:
        left = c.exec_driver_sql("select tablename from pg_tables where schemaname = 'public'").scalars().all()
        assert left == ["alembic_version"]
    engine.dispose()


def test_every_tenant_table_is_named_in_a_policy_migration():
    policies: set[str] = set()
    for path in Path("alembic/versions").glob("*.py"):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        policies |= set(getattr(module, "TABLES", ()))
    assert set(TENANT_TABLES) <= policies


def test_migrated_database_has_every_check_constraint_of_the_models(db):
    """Alembic does not compare check constraints, so a forgotten one would go unnoticed."""
    from sqlalchemy import CheckConstraint, text
    wanted = {(t.name, str(c.name) if str(c.name).startswith("ck_") else f"ck_{t.name}_{c.name}")
              for t in Base.metadata.tables.values() for c in t.constraints if isinstance(c, CheckConstraint)}
    present = {tuple(r) for r in db.execute(text(
        "select conrelid::regclass::text, conname from pg_constraint where contype = 'c'"))}
    shorten = {(t, n[:63]) for t, n in wanted}
    assert sorted(shorten - present) == []
