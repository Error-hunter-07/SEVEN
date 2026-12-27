"""Use the running model's tokenizer. No external vocabulary or network fallback."""
from functools import lru_cache
import json
import requests


@lru_cache(maxsize=64)
def _count(port, process_id, text):
    with requests.Session() as client:
        client.trust_env = False
        response = client.post(f"http://127.0.0.1:{port}/tokenize",
                               json={"content": text, "add_special": False, "parse_special": False},
                               timeout=3, allow_redirects=False)
        response.raise_for_status()
        tokens = response.json()["tokens"]
        if not isinstance(tokens, list) or (text and not tokens):
            raise ValueError("Malformed token count")
        return len(tokens)


def count_tokens(text, role="main"):
    from Runtime.process_manager import ProcessManager
    try:
        pm = ProcessManager.get_instance(role)
        if pm.is_alive():
            return _count(pm.port, pm.process.pid, text)
    except (RuntimeError, AttributeError, requests.RequestException, ValueError, KeyError, TypeError):
        pass
    return len(text.encode("utf-8", errors="replace"))


def validate_payload(payload, role):
    from Runtime.background_process import CTX_SIZE as background
    from Runtime.main_process import CTX_SIZE as main
    from LLMEngine.completion_client import CompletionError
    capacity = background if role == "background" else main
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if count_tokens(encoded, role) + payload.get("max_tokens", 0) + 512 > capacity:
        raise CompletionError("Request exceeds local context budget")
