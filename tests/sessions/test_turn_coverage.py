def test_out_of_order_chunks_leave_only_uncovered_turns():
    from Database.sessions import active_sessions_db_client as sessions
    from MemoryManagement.episodic_memory import chunk_persistence as jobs
    from SessionManager.conversation_reconstructor import recovered_narrative

    sid = "coverage"
    sessions.start_session(sid)
    for i in range(12):
        assert sessions.record_completed_turn(sid, (f"q{i+1}", "answer"))
    jobs.save_chunk_summary("later", sid, "second", 10, 5)
    snapshot = next(s for s in sessions.get_stale_sessions("") if s["session_id"] == sid)
    narrative = recovered_narrative(snapshot)
    assert len(narrative) == 8 and narrative[5] == "second"
    jobs.save_chunk_summary("earlier", sid, "first", 5, 5)
    snapshot = next(s for s in sessions.get_stale_sessions("") if s["session_id"] == sid)
    narrative = recovered_narrative(snapshot)
    assert narrative[:2] == ["first", "second"]
    assert len(narrative) == 4 and "q11" in narrative[2] and "q12" in narrative[3]
    sessions.close_session(sid)
