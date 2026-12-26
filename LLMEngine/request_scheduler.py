"""Serialize requests per model server, sharing the main lock on fallback."""
import threading
from contextlib import contextmanager


_ENDPOINTS = {
    "main":       ("http://127.0.0.1:8081/v1/chat/completions", threading.Lock()),
    "background": ("http://127.0.0.1:8082/v1/chat/completions", threading.Lock()),
}


@contextmanager
def request_slot(payload: dict, role: str):
    if role not in _ENDPOINTS:
        raise ValueError(
            f"Unknown LLM role {role!r} — expected one of {sorted(_ENDPOINTS)}."
        )
    if role == "background":
        from GlobalHelpers.config import settings
        if not settings.background_llm_model_path:
            # Use the same endpoint AND lock as chat when no second server exists.
            role = "main"
            payload = {**payload, "model": settings.llm_model}
    url, lock = _ENDPOINTS[role]
    with lock:
        yield url, payload
