"""Desktop-only preview channel. Only a complete response reaches the agent."""
import json
import re
import time
from contextvars import ContextVar

preview = ContextVar("chat_preview", default=None)

# Suppress inline reasoning even on servers that don't separate reasoning_content.
_HIDDEN = re.compile(r"<(think|thinking|reasoning|analysis)>.*?(?:</\1>|$)", re.I | re.S)
_CONTROL = ("<tool_call", "<|tool_call", "<think", "<reasoning", "<analysis>")
_PRIVATE_HEADERS = ("analysis:", "reasoning:", "internal reasoning:", "system prompt:")


def visible_prefix(text, *, finished=False):
    text = _HIDDEN.sub("", text)
    lower = text.lower()
    # Buffer split headings too. For a labelled analysis block, expose only
    # the answer following an explicit final-answer heading.
    heading = lower.lstrip(" \t\r\n*#")
    if any(heading.startswith(label) for label in _PRIVATE_HEADERS):
        answer = re.search(r"(?im)^\s*[*# ]*final(?: answer)?:[* ]*", text)
        return visible_prefix(text[answer.end():], finished=finished) if answer else ""
    if not finished and any(label.startswith(heading) for label in _PRIVATE_HEADERS):
        return ""
    for marker in _CONTROL[:2]:
        if marker in lower:
            return text[:lower.index(marker)]
    # A control tag can span several tokens. Release ordinary comparisons
    # and HTML as soon as we know they aren't control tags.
    pos = text.rfind("<")
    if pos >= 0 and any(tag.startswith(lower[pos:]) for tag in (*_CONTROL, "<thinking>","<reasoning>")):
        return text[:pos]
    return text


def collect(response, publish):
    """Reassemble llama.cpp SSE into the normal response shape under the request lock."""
    if "application/json" in response.headers.get("Content-Type", ""):
        data = response.json()
        for choice in data.get("choices", []):
            message = choice.get("message", {})
            if isinstance(message.get("content"),str):
                message["content"] = _HIDDEN.sub("",message["content"])
        return data

    content = ""
    calls = {}
    finish = None
    usage = {}
    last = 0
    shown = ""
    for raw in response.iter_lines(chunk_size=1):
        if not raw.startswith(b"data:"):
            continue
        data = raw[5:].strip()
        if data == b"[DONE]":
            break
        packet = json.loads(data)
        if "error" in packet:
            raise ValueError("Model stream failed")
        usage = packet.get("usage") or usage
        if not packet["choices"]:
            continue
        choice = packet["choices"][0]
        delta = choice.get("delta") or {}
        finish = choice.get("finish_reason") or finish
        content += delta.get("content") or ""
        for part in delta.get("tool_calls") or []:
            index = part["index"]
            call = calls.setdefault(index, {"type": "function", "function": {"name": "", "arguments": ""}})
            if part.get("id"):
                call["id"] = part["id"]
            fn = part.get("function") or {}
            for key in ("name", "arguments"):
                call["function"][key] += fn.get(key) or ""

        # Ignore reasoning fields. Hold potential split control tags until the
        # authoritative reply, and clear tentative prose on a native tool call.
        visible = "" if calls else visible_prefix(content)
        now = time.monotonic()
        if visible != shown and (not visible or not shown or finish or now - last >= 0.04):
            publish(visible)
            shown, last = visible, now
    if not finish:
        raise ValueError("Stream ended before finish reason")
    message = {"content": _HIDDEN.sub("", content), "tool_calls": [calls[i] for i in sorted(calls)]}
    return {"choices": [{"message": message, "finish_reason": finish}], "usage": usage}
