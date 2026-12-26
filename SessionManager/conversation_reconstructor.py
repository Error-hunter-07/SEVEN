"""Reconstruct a timeline from completed chunk ranges and uncovered turns."""
from Database.sessions import session_turns_db_client


def recovered_narrative(session):
    turns = session_turns_db_client.get_turns(session["session_id"])
    count = session.get("turn_count", 0)
    chunks = session.get("chunk_summaries") or []
    if turns:
        if [t[0] for t in turns] != list(range(1, count + 1)):
            raise RuntimeError("Session coverage incomplete")
        covered = set()
        for item in chunks:
            if isinstance(item, dict):
                start, end = item["start"], item["end"]
                span = set(range(start, end + 1)) if 1 <= start <= end <= count else set()
                if not span or covered.intersection(span) or not item["summary"].strip():
                    return reconstruct_timeline([], turns)
                covered.update(span)
    elif count and not session.get("full_conversation") and not chunks:
        raise RuntimeError("No recoverable turn evidence")
    return reconstruct_timeline(chunks, turns)


def reconstruct_timeline(chunks, turns):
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
