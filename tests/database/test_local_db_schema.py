"""Schema initialization must fail visibly and remain retryable."""
import sqlite3

import pytest


def test_schema_failure_does_not_mark_database_ready(monkeypatch, tmp_path):
    from Database import local_db

    # Use a separate database so the injected failure cannot affect the
    # user's stored sessions. Earlier CREATE statements may already exist
    # when the failure occurs, as executescript can commit them.
    db_path = tmp_path / "schema-test.db"
    monkeypatch.setattr(local_db, "DB_PATH", str(db_path))
    monkeypatch.setattr(local_db, "_schema_ready", False)

    def fail_schema(conn):
        raise sqlite3.OperationalError("injected schema failure")

    with monkeypatch.context() as failure:
        failure.setattr(local_db, "_ensure_kg_nodes_schema", fail_schema)
        with pytest.raises(RuntimeError, match="kg_nodes") as error:
            local_db._ensure_schema()
        assert isinstance(error.value.__cause__, sqlite3.OperationalError)
        assert not local_db._schema_ready

    # Retrying the idempotent definitions completes the partially created DB.
    local_db._ensure_schema()
    assert local_db._schema_ready
    with sqlite3.connect(db_path) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"working_memory", "kg_nodes", "kg_edges", "durable_jobs", "chunk_receipts"} <= tables
