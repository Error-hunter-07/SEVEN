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


def search(query, before_id=0):
    return (
        local_db.get_connection()
        .execute(
            """SELECT id,kind,body,due,state FROM personal_items
        WHERE (?=0 OR id<?) AND state != 'deleted' AND instr(lower(body),lower(?))>0 ORDER BY id DESC LIMIT 10""",
            (before_id, before_id, query),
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
            """SELECT id,body,due,kind FROM personal_items WHERE due<=?
                        AND state='active' ORDER BY due LIMIT 10""",
            (now,),
        )
        .fetchall()
    )


def claim(candidate, now):
    """Reserve one delivery and advance repeats in the same commit."""
    item_id, _, observed, kind = candidate
    repeat = kind in ("repeat1", "repeat7")
    due = observed
    if repeat:
        period = int(kind[-1]) * 86400
        due += max(1, (now - observed) // period + 1) * period
    with local_db.atomic_transaction():
        db = local_db.get_connection()
        row = db.execute(
            """UPDATE personal_items SET due=?, state=?
            WHERE id=? AND state='active' AND due=? AND due<=? AND kind=?
            RETURNING body""",
            (due, "active" if repeat else "unknown", item_id, observed, now, kind),
        ).fetchone()
        if not row:
            return None
        if repeat:
            # An interrupted occurrence stays unknown without freezing its series.
            item_id = db.execute(
                """INSERT INTO personal_items(kind,body,due,state)
                VALUES ('delivery',?,?,'unknown')""",
                (f"Reminder #{item_id}", observed),
            ).lastrowid
        return item_id, row[0]


def transition(item_id, before, after):
    db = local_db.get_connection()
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


def note_body(item_id):
    row = (
        local_db.get_connection()
        .execute(
            "SELECT body FROM personal_items WHERE kind='note' AND state='active' AND id=?",
            (item_id,),
        )
        .fetchone()
    )
    if not row:
        raise ValueError("No active note")
    return row[0]


def delete(item_id, expected=None):
    # Scrub the body but retain the allocated rowid, including on legacy databases.
    return _change(
        """UPDATE personal_items SET body='',state='deleted'
        WHERE kind='note' AND id=? AND state='active' AND body=?""",
        item_id,
        note_body(item_id) if expected is None else expected,
    )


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


def restore_series(now):
    """Upgrade older failed series once, without retrying uncertain notifications."""
    with local_db.atomic_transaction():
        db = local_db.get_connection()
        rows = db.execute("""SELECT id,kind,due,state FROM personal_items
            WHERE kind IN ('repeat1','repeat7') AND state IN ('unknown','failed')""").fetchall()
        for item_id, kind, observed, status in rows:
            period = int(kind[-1]) * 86400
            due = observed + max(1, (now - observed) // period + 1) * period
            if db.execute(
                """UPDATE personal_items SET state='active',due=?
                WHERE id=? AND state=? AND due=?""",
                (due, item_id, status, observed),
            ).rowcount:
                db.execute(
                    """INSERT INTO personal_items(kind,body,due,state)
                    VALUES ('delivery',?,?,?)""",
                    (f"Reminder #{item_id}", observed, status),
                )
