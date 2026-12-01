"""The migration builds the schema the models describe."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, inspect

from adrobot.db import make_engine
from adrobot.models import Base

ROOT = Path(__file__).resolve().parents[1]


def normalised(sql: str) -> str:
    return " ".join(sql.split())


def model_check_constraints() -> dict[str, set[tuple[str, str]]]:
    """Table -> {(name, SQL)} of the models' CHECK constraints, named by the naming convention."""
    return {
        table.name: {
            (str(constraint.name), normalised(str(constraint.sqltext)))
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint)
        }
        for table in Base.metadata.sorted_tables
    }


def test_ac1_upgrade_head_creates_the_schema_of_the_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")

    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            assert {"campaigns", "streams", "offers", "stream_offers"} <= tables
            context = MigrationContext.configure(connection)
            assert compare_metadata(context, Base.metadata) == []
            # compare_metadata does not compare CHECK constraints, so compare them here.
            inspector = inspect(connection)
            reflected = {
                table: {
                    (check["name"], normalised(check["sqltext"]))
                    for check in inspector.get_check_constraints(table)
                }
                for table in Base.metadata.tables
            }
            assert reflected == model_check_constraints()
    finally:
        engine.dispose()


def test_ac1_downgrade_base_drops_every_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(ROOT / "alembic.ini"))

    command.upgrade(config, "head")
    command.downgrade(config, "base")

    engine = make_engine(url)
    try:
        with engine.connect() as connection:
            assert set(inspect(connection).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()
