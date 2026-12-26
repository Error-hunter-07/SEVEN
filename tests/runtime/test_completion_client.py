from unittest.mock import Mock
import pytest


def test_completion_contract(monkeypatch):
    from LLMEngine import llama_cpp_client as adapter
    response = Mock()
    response.json.return_value = {"choices": [{"message": {"content": None, "tool_calls": [{"id": "x", "function": {"name": "sample"}}]},
                                               "finish_reason": "tool_calls"}], "usage": {"total_tokens": 12}}
    monkeypatch.setattr(adapter.requests, "post", Mock(return_value=response))
    result = adapter.client.complete({})
    assert result.tool_calls == [{"id": "x", "function": {"name": "sample"}}] and result.finish_reason == "tool_calls"
    assert result.usage["total_tokens"] == 12
    response.json.return_value = {"choices": []}
    with pytest.raises(adapter.CompletionError):
        adapter.client.complete({})


def test_timeout_is_retryable(monkeypatch):
    from LLMEngine import llama_cpp_client as adapter
    monkeypatch.setattr(adapter.requests, "post", Mock(side_effect=adapter.requests.Timeout))
    with pytest.raises(adapter.CompletionTimeout) as error:
        adapter.client.complete({})
    assert error.value.retryable


def test_semantic_extraction_uses_normalized_content(monkeypatch):
    from LLMEngine.completion_client import CompletionResult
    from MemoryManagement.semantic_memory import memory_extractor as extractor

    complete = Mock(return_value=CompletionResult('[{"memory":"A fact"}]'))
    monkeypatch.setattr(extractor.completion_client, "complete", complete)
    assert extractor._extract_facts_from_snippet("test", strict=True) == [{"memory": "A fact"}]
    assert complete.call_args.kwargs["role"] == "background"
