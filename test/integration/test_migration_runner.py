"""Live checks of the versioned migration runner and the init_db entry point (DATA-05)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import peewee
import pytest

from api.db.database import DB, DatabaseLock, LockTimeoutError, init_database
from api.db.migrations.runner import (
    DEFAULT_MIGRATIONS_DIR,
    MIGRATION_LOCK_NAME,
    MigrationError,
    add_column_if_missing,
    add_index_if_missing,
    current_version,
    discover,
    run_migrations,
)
from api.db.models.system import SCHEMA_VERSION_KEY, SystemSettings, get_setting
from scripts.render_conf import render
from test.conftest import REPO_ROOT, stack_env
from test.helpers.db import app_connection_settings, scratch_database

pytestmark = pytest.mark.integration

M0001 = '''
VERSION = "0001"

def upgrade(db):
    from api.db.migrations.runner import ensure_system_settings
    ensure_system_settings(db)
    db.execute_sql("CREATE TABLE IF NOT EXISTS scratch (id INT AUTO_INCREMENT PRIMARY KEY, v INT NOT NULL) ENGINE=InnoDB")
'''
M0002 = '''
VERSION = "0002"

def upgrade(db):
    db.execute_sql("INSERT INTO scratch (v) VALUES (%s)", (2,))
'''
M0002_FAIL = '''
VERSION = "0002"

def upgrade(db):
    db.execute_sql("INSERT INTO scratch (v) VALUES (%s)", (2,))
    raise RuntimeError("migration exploded")
'''


@pytest.fixture
def scratch():
    with scratch_database() as name:
        database = init_database(app_connection_settings(name))
        try:
            yield name
        finally:
            database.close_all()
            DB.initialize(None)


def write_migrations(directory: Path, **files: str) -> Path:
    for name, body in files.items():
        (directory / f"{name}.py").write_text(textwrap.dedent(body))
    return directory


def scratch_rows() -> int:
    with DB.connection_context():
        return DB.execute_sql("SELECT COUNT(*) FROM scratch").fetchone()[0]


def test_empty_database_gets_versions_and_schema_version(scratch, tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001, "0002_data": M0002})
    assert run_migrations(DB, migrations) == ["0001", "0002"]
    with DB.connection_context():
        assert get_setting(SCHEMA_VERSION_KEY) == "0002"
        assert current_version() == 2
    assert scratch_rows() == 1


@pytest.mark.serial
def test_second_run_is_idempotent(scratch, tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001, "0002_data": M0002})
    run_migrations(DB, migrations)
    assert run_migrations(DB, migrations) == []
    assert scratch_rows() == 1
    with DB.connection_context():
        assert SystemSettings.select().count() == 1


@pytest.mark.serial
def test_failed_migration_keeps_previous_version(scratch, tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001, "0002_data": M0002_FAIL})
    with pytest.raises(MigrationError, match="0002_data"):
        run_migrations(DB, migrations)
    with DB.connection_context():
        assert get_setting(SCHEMA_VERSION_KEY) == "0001"
    assert scratch_rows() == 0


@pytest.mark.serial
def test_concurrent_runners_apply_once(scratch, tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001, "0002_data": M0002})
    barrier = threading.Barrier(2)
    results: list[list[str]] = []
    errors: list[BaseException] = []

    def runner() -> None:
        try:
            barrier.wait(timeout=10)
            results.append(run_migrations(DB, migrations))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=runner) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    assert sorted(results) == [[], ["0001", "0002"]]
    assert scratch_rows() == 1


@pytest.mark.serial
def test_lock_timeout_raises_then_succeeds_after_release(scratch, tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001})
    holder = DatabaseLock(MIGRATION_LOCK_NAME, timeout=5)
    holder.acquire()
    try:
        with pytest.raises(LockTimeoutError):
            run_migrations(DB, migrations, lock_timeout=1)
    finally:
        holder.release()
    assert run_migrations(DB, migrations, lock_timeout=5) == ["0001"]


def test_real_migrations_apply_and_match_highest_prefix(scratch):
    highest = max(int(m.group(1)) for p in DEFAULT_MIGRATIONS_DIR.glob("*.py") if (m := re.match(r"^(\d{4})_", p.name)))
    applied = run_migrations(DB)
    assert applied[0] == "0001" and applied[-1] == "%04d" % highest
    with DB.connection_context():
        assert get_setting(SCHEMA_VERSION_KEY) == "%04d" % highest


def test_discover_rejects_version_mismatch(tmp_path):
    write_migrations(tmp_path, **{"0003_bad": 'VERSION = "0004"\ndef upgrade(db):\n    pass\n'})
    with pytest.raises(MigrationError, match="VERSION"):
        discover(tmp_path)


def test_alter_helpers_are_idempotent(scratch, tmp_path):
    run_migrations(DB, write_migrations(tmp_path, **{"0001_base": M0001}))
    with DB.connection_context():
        assert add_column_if_missing(DB, "scratch", "note", peewee.CharField(max_length=20, default=""))
        assert not add_column_if_missing(DB, "scratch", "note", peewee.CharField(max_length=20, default=""))
        assert add_index_if_missing(DB, "scratch", ("v",))
        assert not add_index_if_missing(DB, "scratch", ("v",))


def _conf_env(db_name: str) -> dict[str, str]:
    env = stack_env()
    return {
        "PATH": "/usr/bin:/bin",
        "MYSQL_DBNAME": db_name,
        "MYSQL_USER": env["MYSQL_USER"],
        "MYSQL_HOST": "127.0.0.1",
        "MYSQL_PORT": env.get("MYSQL_PORT", "3306"),
        "MYSQL_PASSWORD": env["MYSQL_PASSWORD"],
        "REDIS_PASSWORD": "x",
        "MINIO_PASSWORD": "x",
        "ELASTIC_PASSWORD": "x",
        # The renderer requires a key of at least 32 characters; this value is obviously fake (plan 02-04).
        "SECRET_KEY": "fake-test-secret-key-0123456789abcdef-ZZ",
    }


def test_init_db_entry_point_exit_codes(scratch, tmp_path):
    conf = tmp_path / "service_conf.yaml"
    conf.write_text(render((REPO_ROOT / "conf/service_conf.yaml.template").read_text(), _conf_env(scratch)))
    base = _conf_env(scratch)
    run = lambda extra: subprocess.run([sys.executable, "-m", "api.db.init_db"], capture_output=True, text=True, cwd=REPO_ROOT, check=False, env={**base, **extra})  # noqa: E731
    ok = run({"SERVICE_CONF": str(conf)})
    assert ok.returncode == 0, ok.stdout + ok.stderr
    with DB.connection_context():
        assert get_setting(SCHEMA_VERSION_KEY) is not None
        rows = SystemSettings.select().count()
    assert run({"SERVICE_CONF": str(conf)}).returncode == 0
    with DB.connection_context():
        assert SystemSettings.select().count() == rows
    missing = run({"SERVICE_CONF": str(tmp_path / "absent.yaml")})
    assert missing.returncode == 1
    assert "configuration error" in missing.stdout


@pytest.mark.serial
def test_run_migrations_binds_version_io_to_the_given_db(tmp_path):
    migrations = write_migrations(tmp_path, **{"0001_base": M0001})
    with scratch_database() as name_a, scratch_database() as name_b:
        pool_a = init_database(app_connection_settings(name_a))
        init_database(app_connection_settings(name_b))  # the global DB now points at B
        try:
            assert run_migrations(pool_a, migrations) == ["0001"]
            for pool, expected in ((pool_a, 1), (DB, 0)):
                with pool.connection_context():
                    count = pool.execute_sql(
                        "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()"
                    ).fetchone()[0]
                    assert (count > 0) == bool(expected)
            with pool_a.connection_context(), pool_a.bind_ctx([SystemSettings]):
                assert get_setting(SCHEMA_VERSION_KEY) == "0001"
            with DB.connection_context():
                assert list(DB.execute_sql("SHOW TABLES").fetchall()) == []
        finally:
            pool_a.close_all()
            DB.close_all()
            DB.initialize(None)


@pytest.mark.serial
def test_unique_index_request_with_nonunique_existing_index_fails_loudly(scratch):
    with DB.connection_context():
        DB.execute_sql("CREATE TABLE idx_t (id INT AUTO_INCREMENT PRIMARY KEY, c INT NOT NULL, d INT NOT NULL, e INT NOT NULL) ENGINE=InnoDB")
        DB.execute_sql("CREATE INDEX ix_c ON idx_t (c)")
        DB.execute_sql("CREATE UNIQUE INDEX ux_d ON idx_t (d)")
        assert not add_index_if_missing(DB, "idx_t", ("c",), unique=False)
        with pytest.raises(MigrationError, match="different uniqueness"):
            add_index_if_missing(DB, "idx_t", ("c",), unique=True)
        assert add_index_if_missing(DB, "idx_t", ("e",), unique=True)
        assert not add_index_if_missing(DB, "idx_t", ("e",), unique=True)
        assert not add_index_if_missing(DB, "idx_t", ("d",), unique=True)
        with pytest.raises(MigrationError, match="different uniqueness"):
            add_index_if_missing(DB, "idx_t", ("d",), unique=False)


def _s(value) -> str:
    return value.decode() if isinstance(value, bytes) else value


def _dialog_columns() -> set[str]:
    with DB.connection_context():
        return {c.name for c in DB.get_columns("dialog")}


def _dialog_indexed() -> set[tuple[str, ...]]:
    with DB.connection_context():
        return {tuple(i.columns) for i in DB.get_indexes("dialog")}


@pytest.fixture
def assistant_migrations(tmp_path):
    for number, name, _ in discover(DEFAULT_MIGRATIONS_DIR):
        if number <= 3:
            shutil.copyfile(DEFAULT_MIGRATIONS_DIR / name, tmp_path / name)
    return tmp_path


def test_migration_0003_adds_the_assistant_columns_to_an_old_database_and_is_idempotent(scratch, assistant_migrations):
    """An existing 0002 database gets ``created_by`` and ``permission`` with their indexes; a rerun of the body changes nothing."""
    assert run_migrations(DB, assistant_migrations) == ["0001", "0002", "0003"]
    with DB.connection_context():
        DB.execute_sql("INSERT INTO dialog (id, tenant_id, llm_id, rerank_id, llm_setting, prompt_config, kb_ids, created_by, permission) VALUES ('d1', 't1', 'm', '', '{}', '{}', '[]', 'x', 'team')")
        DB.execute_sql("ALTER TABLE dialog DROP INDEX dialog_created_by, DROP INDEX dialog_permission")
        DB.execute_sql("ALTER TABLE dialog DROP COLUMN created_by, DROP COLUMN permission")
        DB.execute_sql("UPDATE system_settings SET value = '0002' WHERE name = 'schema.version'")
    assert {"created_by", "permission"}.isdisjoint(_dialog_columns())

    assert run_migrations(DB, assistant_migrations) == ["0003"]
    assert {"created_by", "permission"} <= _dialog_columns()
    assert {("created_by",), ("permission",)} <= _dialog_indexed()
    with DB.connection_context():
        row = DB.execute_sql("SELECT created_by, permission FROM dialog WHERE id = 'd1'").fetchone()
        shape = DB.execute_sql(
            "SELECT column_name, column_type, is_nullable FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'dialog' AND column_name IN ('created_by', 'permission')"
        ).fetchall()
    assert tuple(row) == ("", "me"), "existing rows get the column defaults"
    assert {(_s(n), _s(t), _s(null)) for n, t, null in shape} == {("created_by", "varchar(32)", "NO"), ("permission", "varchar(16)", "NO")}

    # The body again, as a crash between the ALTER and the version write would leave it.
    migration = next(m for number, _, m in discover(assistant_migrations) if number == 3)
    before = (_dialog_columns(), _dialog_indexed())
    with DB.connection_context():
        migration.upgrade(DB)
        migration.upgrade(DB)
    assert (_dialog_columns(), _dialog_indexed()) == before


def test_migration_0003_finishes_after_the_columns_were_added_but_not_the_indexes(scratch, assistant_migrations):
    run_migrations(DB, assistant_migrations)
    with DB.connection_context():
        DB.execute_sql("ALTER TABLE dialog DROP INDEX dialog_permission")
        DB.execute_sql("UPDATE system_settings SET value = '0002' WHERE name = 'schema.version'")
    assert ("permission",) not in _dialog_indexed()
    assert run_migrations(DB, assistant_migrations) == ["0003"]
    assert ("permission",) in _dialog_indexed()
