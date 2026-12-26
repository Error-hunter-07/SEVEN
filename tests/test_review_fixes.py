"""Regression tests for fixes identified during the implementation review."""

from types import SimpleNamespace

import pytest


class _FakeEncoding:
    def encode(self, text):
        return text.split()


def _disable_tiktoken_download(monkeypatch):
    import tiktoken
    monkeypatch.setattr(tiktoken, "get_encoding", lambda _name: _FakeEncoding())


def test_background_model_settings_are_optional(monkeypatch):
    from GlobalHelpers import config

    values = {
        "DEFAULT_PERSIST_DIR": "./data/chroma",
        "DEFAULT_EMBEDDING_MODEL": "test-model",
        "DB_USER": "unused",
        "DB_PASSWORD": "unused",
        "DB_NAME": "unused",
        "LLM_MODEL": "main-model",
        "LLM_MODEL_PATH": "main.gguf",
        "LLM_CLI_PATH": "llama-server",
        "MMPROJ_PATH": "unused",
    }
    monkeypatch.setattr(config.os, "getenv", lambda key, default=None: values.get(key, default))

    settings = config._load_settings()

    assert settings.background_llm_model_path == ""
    assert settings.background_llm_cli_path == ""
    assert settings.background_llm_model == "main-model"


def test_tool_schema_only_requires_parameters_without_defaults():
    from ToolCalling.tool_schema import build_tool_schema

    def sample(required, optional="default"):
        return required, optional

    schema = build_tool_schema({"required": "str", "optional": "str"}, sample)

    assert schema["required"] == ["required"]


def test_tool_schema_preserves_array_and_object_types():
    from typing import Any
    from ToolCalling.tool_schema import build_tool_schema

    def sample(items: list[str], metadata: dict[str, int], value: Any = None):
        return items, metadata, value

    schema = build_tool_schema({
        "items": "list - values",
        "metadata": "dict - metadata",
        "value": "any - JSON value",
    }, sample)

    assert schema["properties"]["items"] == {
        "type": "array", "items": {"type": "string"}, "description": "list - values"
    }
    assert schema["properties"]["metadata"]["type"] == "object"
    assert "type" not in schema["properties"]["value"]
    assert schema["required"] == ["items", "metadata"]


def test_history_trimming_keeps_complete_user_turns(monkeypatch):
    from LLMEngine import history_manager

    monkeypatch.setattr(history_manager, "MAX_HISTORY_TURNS", 1)
    monkeypatch.setattr(history_manager, "messages", [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "old"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "old-call"}]},
        {"role": "tool", "tool_call_id": "old-call", "content": "old result"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "latest"},
        {"role": "assistant", "content": "latest answer"},
    ])

    assert history_manager.get_trimmed_history() == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "latest"},
        {"role": "assistant", "content": "latest answer"},
    ]


def test_tool_type_error_does_not_retry_callable(monkeypatch):
    _disable_tiktoken_download(monkeypatch)
    from ToolCalling import tool_executor as executor
    from ToolCalling.tool_definition import Tool

    calls = []

    def side_effect_then_type_error(value="x"):
        calls.append(value)
        raise TypeError("failure inside tool")

    monkeypatch.setattr(
        executor.registry,
        "get_tool",
        lambda name: Tool("sample", "sample", {"value": "str"}, side_effect_then_type_error),
    )

    result = executor._run_call({"tool": "sample", "arguments": {"value": "once"}})

    assert calls == ["once"]
    assert "failed" in result.lower()


def test_malformed_native_tool_arguments_are_not_run(monkeypatch):
    _disable_tiktoken_download(monkeypatch)
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor.registry, "get_tool", lambda name: SimpleNamespace(
        parameters={}, func=lambda: calls.append(name)
    ))

    result = executor.execute_tool_calls(native_tool_calls=[{
        "id": "call-1",
        "function": {"name": "sample", "arguments": "{"},
    }])

    assert calls == []
    assert "Invalid JSON" in result["call-1"]


def test_graph_proposal_timeout_returns_none(monkeypatch):
    _disable_tiktoken_download(monkeypatch)
    import requests
    from KnowledgeGraph import operation_proposer as proposer
    from KnowledgeGraph.entity_resolver import ResolutionResult
    from KnowledgeGraph.subgraph_retriever import Subgraph

    entity = SimpleNamespace(type="Concept", heading="test")
    resolved = [ResolutionResult(entity, "node-1", True, "created", 1.0, "Node")]
    monkeypatch.setattr(
        proposer.llm_request_lock,
        "post_completion",
        lambda *args, **kwargs: (_ for _ in ()).throw(requests.exceptions.Timeout()),
    )

    assert proposer.propose_operations(resolved, Subgraph(text=""), []) is None


def test_queue_status_reports_total_and_pending(monkeypatch):
    from KnowledgeGraph import memory_selector

    monkeypatch.setattr(memory_selector, "count_total", lambda: 12)
    monkeypatch.setattr(memory_selector, "count_pending", lambda: 4)

    assert memory_selector.get_queue_status() == (12, 4)


def test_chunk_worker_flush_waits_until_summary_is_persisted(monkeypatch):
    # The worker now acknowledges only after the SQLite update commits.
    from LLMEngine.workers import chunk_summary_worker as worker
    from Database.sessions import active_sessions_db_client as sessions
    import uuid

    sid = str(uuid.uuid4())
    sessions.start_session(sid)
    monkeypatch.setattr(worker.summarizer, "summarize_chunk", lambda turns: "summary")
    worker.start()
    worker.queue_chunk(sid, [("last user turn", "last answer")])
    assert worker.flush_and_wait(timeout=3)
    assert sessions.get_chunk_summaries(sid) == ["summary"]
    sessions.close_session(sid)
