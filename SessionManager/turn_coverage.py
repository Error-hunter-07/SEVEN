"""Reconstruct a timeline from completed chunk ranges and uncovered turns."""
from Database import local_db


def recovered_narrative(session):
    chunks = session.get("chunk_summaries") or []
    turns = local_db.get_connection().execute(
        "SELECT number,question,answer FROM session_turns WHERE session_id=? ORDER BY number",
        (session["session_id"],)).fetchall()
    legacy = [item for item in chunks if isinstance(item, str)]
    if not turns:
        return [item if isinstance(item, str) else item["summary"] for item in chunks]

    timeline = {}
    covered = set()
    for chunk in chunks:
        if isinstance(chunk, dict):
            timeline[chunk["start"]] = chunk["summary"]
            covered.update(range(chunk["start"], chunk["end"] + 1))
    for number, question, answer in turns:
        if number not in covered:
            timeline[number] = f"Turn {number}\nuser: {question}\nassistant: {answer}"
    return legacy + [timeline[index] for index in sorted(timeline)]
