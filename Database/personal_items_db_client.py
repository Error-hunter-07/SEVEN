"""Storage operations share the existing thread-local transaction boundary."""

import time

from Database import local_db


def add(kind, text, due):
    db = local_db.get_connection()
    row = db.execute(
        "INSERT INTO personal_items(kind,body,due) VALUES (?,?,?)", (kind, text, due)
    )
    db.commit()
    return row.lastrowid


def search(query):
    return (
        local_db.get_connection()
        .execute(
            """SELECT id,kind,body,due,state FROM personal_items
        WHERE instr(lower(body),lower(?))>0 ORDER BY id DESC LIMIT 10""",
            (query,),
        )
        .fetchall()
    )


def finish(item_id, kind, state):
    db = local_db.get_connection()
    updated = db.execute(
        """UPDATE personal_items SET state=? WHERE id=? AND state='active'
        AND (kind=? OR (?='reminder' AND kind IN ('timer','repeat1','repeat7')))""",
        (state, item_id, kind, kind),
    )
    db.commit()
    return updated.rowcount


def due(now):
    return (
        local_db.get_connection()
        .execute(
            """SELECT id,body FROM personal_items WHERE due<=?
                        AND state='active' ORDER BY due LIMIT 10""",
            (now,),
        )
        .fetchall()
    )


def transition(item_id, before, after):
    db = local_db.get_connection()
    if after == "submitted":
        row = db.execute(
            "SELECT kind,due FROM personal_items WHERE id=?", (item_id,)
        ).fetchone()
        if row and row[0] in ("repeat1", "repeat7"):
            import time

            period = int(row[0][-1]) * 86400
            due = row[1] + max(1, (time.time() - row[1]) // period + 1) * period
            count = db.execute(
                "UPDATE personal_items SET due=?, state='active' WHERE id=? AND state=?",
                (due, item_id, before),
            ).rowcount
            db.commit()
            return count
    updated = db.execute(
        "UPDATE personal_items SET state=? WHERE id=? AND state=?",
        (after, item_id, before),
    )
    db.commit()
    return updated.rowcount


def _change(sql, *args):
    db = local_db.get_connection()
    if db.execute(sql, args).rowcount != 1:
        raise ValueError("No matching active item")
    db.commit()
    return "Updated"


def update(kind, item_id, text):
    return _change(
        "UPDATE personal_items SET body=? WHERE kind=? AND id=? AND state='active'",
        text,
        kind,
        item_id,
    )


def delete(item_id):
    return _change("DELETE FROM personal_items WHERE kind='note' AND id=?", item_id)


def snooze(item_id, minutes):
    return _change(
        """UPDATE personal_items SET due=?, state='active' WHERE id=?
        AND kind IN ('timer','reminder','repeat1','repeat7') AND state IN ('active','submitted')""",
        time.time() + minutes * 60,
        item_id,
    )


def briefing():
    return local_db.get_connection().execute("""SELECT kind,body,due FROM personal_items
        WHERE state='active' AND kind NOT IN ('note','routine') ORDER BY due IS NULL,due LIMIT 8""")


def routine(item_id):
    return (
        local_db.get_connection()
        .execute(
            "SELECT body FROM personal_items WHERE kind='routine' AND id=?", (item_id,)
        )
        .fetchone()
    )
