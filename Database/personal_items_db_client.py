"""Storage operations share the existing thread-local transaction boundary."""
from Database import local_db


def add(kind, text, due):
    db = local_db.get_connection()
    row = db.execute("INSERT INTO personal_items(kind,body,due) VALUES (?,?,?)", (kind,text,due))
    db.commit()
    return row.lastrowid


def search(query):
    return local_db.get_connection().execute("""SELECT id,kind,body,due,state FROM personal_items
        WHERE instr(lower(body),lower(?))>0 ORDER BY id DESC LIMIT 10""", (query,)).fetchall()


def finish(item_id, kind, state):
    db = local_db.get_connection()
    updated = db.execute("""UPDATE personal_items SET state=? WHERE id=? AND state='active'
        AND (kind=? OR (?='reminder' AND kind='timer'))""", (state,item_id,kind,kind))
    db.commit()
    return updated.rowcount


def due(now):
    return local_db.get_connection().execute("""SELECT id,body FROM personal_items WHERE due<=?
                        AND state='active' ORDER BY due LIMIT 10""", (now,)).fetchall()


def transition(item_id, before, after):
    db = local_db.get_connection()
    updated = db.execute("UPDATE personal_items SET state=? WHERE id=? AND state=?",
                         (after,item_id,before))
    db.commit()
    return updated.rowcount
