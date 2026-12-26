"""Reconstruct a timeline from completed chunk ranges and uncovered turns."""
from Database.sessions import session_turns_db_client


def recovered_narrative(session):
    return reconstruct_timeline(session.get("chunk_summaries") or [],
                                session_turns_db_client.get_turns(session["session_id"]))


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
