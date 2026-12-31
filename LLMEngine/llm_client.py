"""Build budgeted chat requests and normalize agent tool call IDs."""
import uuid
from GlobalHelpers.config import settings
from GlobalHelpers.logger import get_logger
from LLMEngine.llama_cpp_client import client as completion_client
from PromptBuilder.token_manager import prepare_request
from ToolCalling import tool_schema
from ToolCalling.tool_catalog import registry

log = get_logger(__name__)
MAX_RESPONSE_TOKENS = 2048


def request_completion(
    request_messages: list[dict],
    use_tools: bool = True,
    allowed_tool_names: set[str] | frozenset[str] | None = None,
    memory_context: str = "",
    current_index: int = 0,
    response_schema: dict | None = None,
) -> dict:
    """
    Returns a dict with:
        text            str   — content field from the model (may be empty)
        native_calls    list  — tool_calls list if finish_reason=tool_calls, else []
        finish_reason   str   — stop | tool_calls | length | null

    use_tools=False skips sending the "tools" schema entirely — use this
    for text-only follow-up requests (e.g. "now give your text reply")
    where forcing tool-call grammar serves no purpose and increases the
    chance of a truncated/invalid generation, especially for code-heavy
    replies.

    """
    payload = {
        "model":       settings.llm_model,
        "messages":    request_messages,
        "temperature": 0.7,
        "max_tokens":  MAX_RESPONSE_TOKENS,
    }
    if response_schema is not None:
        payload.update(temperature=0, max_tokens=192,
                       response_format={"type": "json_schema", "json_schema": {
                           "name": "task", "strict": True, "schema": response_schema}})
    if use_tools:
        available_tools = [t for t in registry.list_tools() if t.enabled and t.name in (allowed_tool_names or ())]
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name":        tool.name,
                    "description": tool.description,
                    "parameters":  tool_schema.build_tool_schema(tool.parameters, tool.func),
                }
            }
            for tool in available_tools
        ]

    # Recalculate for every agent iteration using its actual tool schemas.
    payload["messages"] = prepare_request(
        request_messages, payload.get("tools"), memory_context, current_index,
        response_tokens=payload["max_tokens"],
    )
    # Only foreground agent requests opt into the desktop preview.
    from .chat_stream import preview
    callback = preview.get()
    options = {"on_preview": callback} if callback else {}
    response = completion_client.complete(payload, timeout=180, **options)
    finish_reason = response.finish_reason
    native_calls = response.tool_calls
    for tool_call in native_calls:
        if isinstance(tool_call, dict) and not tool_call.get("id"):
            tool_call["id"] = f"call_{uuid.uuid4().hex}"

    # Detect truncated tool-call arguments: confirmed via llama-server
    # logs to occur at exactly max_tokens decoded, mid tool-call JSON
    # ("unexpected end of input", "missing closing quote"). If truncated,
    # the arguments are unreliable — discard rather than risk a malformed
    # downstream call.
    if finish_reason == "length" and native_calls:
        log.warning(
            "Response truncated at max_tokens mid tool-call — "
            "discarding likely-incomplete tool_calls."
        )
        native_calls = []

    return {
        "text":          response.content,
        "native_calls":  native_calls,
        "finish_reason": finish_reason,
    }
