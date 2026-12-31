"""Private planning, hybrid retrieval and final-answer boundaries."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from LLMEngine import agent_turn_service as agent
from LLMEngine.chat_stream import preview, visible_prefix
from ToolCalling import discovery
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry


@pytest.fixture
def service_factory(monkeypatch):
    monkeypatch.setattr(agent.prompt_builder, "build_dynamic_context", lambda _: "")
    monkeypatch.setattr(agent.extraction_worker, "queue_turn", lambda *a: None)
    return lambda model: agent.AgentTurnService(uuid4().hex, complete=model)


def test_tool_choice_and_planning_never_stream_or_enter_history(service_factory):
    events, previews = [], []
    responses = iter([
        {"text": '{"goal":"private objective"}'},
        {"text": '{"capabilities":["arithmetic calculation"]}'},
        {"text": "private execution draft", "native_calls": [{
            "id": "calc", "type": "function",
            "function": {"name": "calculate", "arguments": '{"expression":"6*7"}'},
        }]},
        {"text": "private conclusion"},
        {"text": "<think>private thoughts</think>42"},
    ])

    def complete(messages, **opts):
        response = next(responses)
        if preview.get():
            assert not opts["use_tools"] and "response_schema" not in opts
            for draft in ("private objective", "private execution draft", "private conclusion"):
                assert draft not in str(messages)
            assert "succeeded" in str(messages)
            preview.get()(visible_prefix(response["text"]))
        return response

    token = preview.set(previews.append)
    try:
        service = service_factory(complete)
        result = service.ask_result("calculate 6*7", lambda event: events.append(event.status))
    finally:
        preview.reset(token)
    assert result.text == "42" and previews == ["42"]
    assert "private objective" not in str(service.context.messages)
    assert "private execution draft" not in str(service.context.messages)
    stages = ["understanding", "capabilities", "discovering", "executing", "generating"]
    assert [s for s in events if s in stages] == stages


def test_chat_skips_dispatch_and_uses_independent_writer(service_factory):
    complete = Mock(side_effect=[
        {"text": '{"goal":"greeting"}'},
        {"text": '{"capabilities":[]}'},
        {"text": "Hi!"},
    ])
    result = service_factory(complete).ask_result("hello")
    assert result.text == "Hi!"
    assert all(not c.kwargs["use_tools"] for c in complete.call_args_list)
    assert "response_schema" not in complete.call_args.kwargs


def test_semantic_match_without_keyword_and_catalog_cache(monkeypatch):
    import sys
    calls = []
    def encode(texts):
        calls.append(texts)
        return [[1, 0] if "umbrella" in s or "weather" in s else [0, 1] for s in texts]

    db = sys.modules["Database.chroma_db"]
    monkeypatch.setattr(db, "semantic_memory_db", SimpleNamespace(embed_texts=encode))
    weather = registry.get_tool("get_weather")
    monkeypatch.setattr(weather, "enabled", True)
    tools = [weather, registry.get_tool("calculate")]
    for _ in range(2):
        query = "umbrella?"
        assert select(query, tools, discovery=discovery.Discovery(query, [])) == {"get_weather"}
    assert len(calls) == 3  # catalog once, two independent queries
    monkeypatch.setattr(weather, "enabled", False)
    assert not select(query, tools, discovery=discovery.Discovery(query, []))


def test_encoder_failure_still_uses_capability_terms(monkeypatch):
    monkeypatch.setattr(discovery, "semantic", Mock(side_effect=RuntimeError("offline")))
    tool = registry.get_tool("get_weather")
    monkeypatch.setattr(tool, "enabled", True)
    search = discovery.Discovery("umbrella?", ["weather forecast"])
    assert select("umbrella?", [tool], discovery=search) == {"get_weather"}
    assert not select("umbrella?", [tool], discovery=search, budget=1)


def test_discovery_cannot_unlock_explicit_writes():
    search = discovery.Discovery("hi", ["store semantic memory"])
    assert not select("hi", [registry.get_tool("store_semantic_memory")], discovery=search)


def test_split_reasoning_is_not_a_preview():
    private = "Reasoning: private planning\n"
    for i in range(len(private) + 1):
        assert not visible_prefix(private[:i])
    assert visible_prefix(private + "Final answer: 42") == "42"
    assert visible_prefix("<analysis>private</analysis>OK") == "OK"
    assert visible_prefix("A", finished=True) == "A"


def test_repeated_successful_lookup_goes_to_writer_once(service_factory, monkeypatch):
    weather = registry.get_tool("get_weather")
    monkeypatch.setattr(weather, "enabled", True)
    lookup = {"native_calls": [{"id": "lookup", "type": "function", "function": {
        "name": "get_weather", "arguments": '{"city":"Delhi"}'}}]}
    model = Mock(side_effect=[
        {"text": '{"goal":"check rain"}'},
        {"text": '{"capabilities":["weather in Delhi"]}'},
        lookup, lookup, {"text": "Bring an umbrella."},
    ])
    dispatch = Mock(return_value={"lookup": '{"status":"succeeded","data":"rain"}'})
    service = service_factory(model)
    with service.context.bind():
        result = service._run_turn("Do I need an umbrella in Delhi?", None, dispatch)
    dispatch.assert_called_once()
    assert "get_weather" in dispatch.call_args.kwargs["allowed_tool_names"]
    assert result.final_text == "Bring an umbrella."
    assert not model.call_args.kwargs["use_tools"]
