from types import SimpleNamespace


def _response():
    return SimpleNamespace(raise_for_status=lambda: None,
                           json=lambda: {"choices": [{"message": {"content": "ok"}}]})


def test_background_falls_back_to_main_endpoint_and_model(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llama_cpp_client as transport

    monkeypatch.setattr(config, "settings", SimpleNamespace(
        background_llm_model_path="", llm_model="main"
    ))
    sent = []
    monkeypatch.setattr(transport.requests, "post", lambda url, **kw: sent.append((url, kw)) or _response())
    payload = {"model": "background", "messages": []}
    assert transport.client.complete(payload, role="background").content == "ok"
    assert sent[0][0] == "http://127.0.0.1:8081/v1/chat/completions"
    assert sent[0][1]["json"]["model"] == "main"
    assert payload["model"] == "background"


def test_configured_background_keeps_its_endpoint(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llama_cpp_client as transport

    monkeypatch.setattr(config, "settings", SimpleNamespace(background_llm_model_path="small.gguf"))
    sent = []
    monkeypatch.setattr(transport.requests, "post", lambda url, **kw: sent.append((url, kw)) or _response())
    transport.client.complete({"model": "small"}, role="background")
    assert sent[0][0] == "http://127.0.0.1:8082/v1/chat/completions"
    assert sent[0][1]["json"]["model"] == "small"
