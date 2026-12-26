"""Exercise lifecycle boundaries without loading local models."""
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest


def test_import_is_inert(tmp_path):
    script = """
from unittest.mock import patch
with patch('threading.Thread.start', side_effect=AssertionError('thread started')), \
     patch('subprocess.Popen', side_effect=AssertionError('process started')):
    import LLMEngine.cli
    import LLMEngine.llm_client
"""
    subprocess.run([sys.executable, "-c", script], check=True,
                   env={**os.environ, "SEVEN_DATA_DIR": str(tmp_path)}, timeout=30)
    assert not (tmp_path / "seven_local.db").exists()


def test_session_flush_precedes_server_shutdown(monkeypatch):
    from Runtime import application as app

    events = []
    main = Mock(session_id="session")
    main.stop_from_cli.side_effect = lambda: events.append("stop")
    monkeypatch.setattr(app, "configure_logging", Mock())
    monkeypatch.setattr(app, "chroma_db", Mock(wait_for_chroma=Mock(return_value=False)))
    monkeypatch.setattr(app.process_manager, "bootstrap_all_models", lambda: main)
    monkeypatch.setattr(app.background_process, "stop_if_running", Mock())
    for name in ("working_memory_lifecycle", "episodic_memory_lifecycle",
                 "chunk_summary_worker", "reflection_worker", "extraction_worker"):
        monkeypatch.setattr(app, name, Mock())
    app.chunk_summary_worker.flush_and_wait.side_effect = lambda **kw: events.append("replay")
    monkeypatch.setattr(app, "on_session_start", lambda sid: events.append("recover"))
    monkeypatch.setattr(app, "on_session_end", lambda sid: events.append("close"))
    with pytest.raises(KeyboardInterrupt):
        with app.application() as service:
            monkeypatch.setattr(service, "flush_pending_chunk", lambda **kw: events.append("flush"))
            raise KeyboardInterrupt
    assert events == ["replay", "recover", "flush", "close", "stop"]


def test_agent_turn_keeps_plain_text_and_batches_five_turns(monkeypatch):
    from LLMEngine import agent_turn_service as agent
    from LLMEngine.terminal_formatter import format_for_display

    session = "test-plain-turns"
    agent.active_sessions_db_client.start_session(session)
    monkeypatch.setattr(agent.history_manager, "messages", [])
    monkeypatch.setattr(agent.prompt_builder, "build_dynamic_context", lambda query: "")
    monkeypatch.setattr(agent, "extraction_worker", Mock())
    monkeypatch.setattr(agent, "chunk_summary_worker", Mock())
    service = agent.AgentTurnService(session, complete=lambda *a, **kw: {"text": "**ok**"})
    try:
        for _ in range(5):
            assert service.ask("test") == "**ok**"
        assert agent.extraction_worker.queue_turn.call_count == 5
        agent.chunk_summary_worker.queue_chunk.assert_called_once()
        assert agent.history_manager.messages[-1]["content"] == "**ok**"
        assert "\033[" in format_for_display("**ok**")
    finally:
        agent.active_sessions_db_client.close_session(session)
