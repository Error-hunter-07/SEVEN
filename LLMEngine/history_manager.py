"""
LLMEngine/history_manager.py

Owns the conversation history list and the trimming logic that keeps it
inside the model's context window. Previously this state and logic lived
directly inside llm_client.py, mixed in with process bootstrap, HTTP
request building, and the background extraction queue — this module
gives it one focused job.
"""

# Keep only the last N user/assistant pairs. System message is always kept.
MAX_HISTORY_TURNS = 4

messages: list[dict] = []


def set_system_message(content: str) -> None:
    """Replaces the existing system message (position 0), or inserts one
    if none exists yet."""
    fresh_system = {"role": "system", "content": content}
    if messages and messages[0]["role"] == "system":
        messages[0] = fresh_system
    else:
        messages.insert(0, fresh_system)


def append_user_message(content: str) -> None:
    messages.append({"role": "user", "content": content})


def append_message(message: dict) -> None:
    """For appending pre-built messages, e.g. the assistant's history entry
    (which may include tool_calls)."""
    messages.append(message)


def get_full_history() -> list[dict]:
    return messages


def get_trimmed_history(history=None) -> list[dict]:
    """
    Keep the system message and the last MAX_HISTORY_TURNS user turns.
    A turn includes assistant tool-call and tool-result messages, so
    trimming cannot leave an unmatched tool response at the front.
    Never mutates the original list.
    """
    source = messages if history is None else history
    system = [m for m in source if m["role"] == "system"]
    conversation = [m for m in source if m["role"] != "system"]
    user_positions = [i for i, message in enumerate(conversation) if message["role"] == "user" and not message.get("_kind")]
    if len(user_positions) > MAX_HISTORY_TURNS:
        conversation = conversation[user_positions[-MAX_HISTORY_TURNS]:]
    trimmed = conversation
    return system + trimmed
