import sqlite3
from Database import local_db


def test_upgrade_copy_of_original_turn_table(tmp_path):
    with sqlite3.connect(tmp_path / "original.sqlite") as original:
        original.execute("""CREATE TABLE session_turns (
            session_id TEXT NOT NULL, number INTEGER NOT NULL,
            question TEXT NOT NULL, answer TEXT NOT NULL,
            PRIMARY KEY(session_id, number))""")
        original.execute("INSERT INTO session_turns VALUES ('legacy',1,'question','answer')")
        original.commit()
        with sqlite3.connect(tmp_path / "upgraded.sqlite") as copy:
            original.backup(copy)
            for _ in range(2):
                local_db._ensure_session_turns_schema(copy)
                local_db._ensure_semantic_write_operations_schema(copy)
            assert copy.execute("SELECT * FROM session_turns").fetchall() == [
                ("legacy", 1, "question", "answer", None)]
            assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
