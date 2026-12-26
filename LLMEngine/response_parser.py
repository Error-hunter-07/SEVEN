"""Normalize model text for storage and reuse without terminal formatting."""
import re

# Mirrors ToolCalling/tool_call_parser.py's tolerant tag matcher — see that file for
# why: some local models emit a pipe-delimited variant of the tool-call
# wrapper instead of the canonical <tool_call>...</tool_call>. Whether or
# not the payload inside parses as valid JSON and actually executes, the
# wrapper itself should never be shown to the user or stored anywhere.
_TOOL_CALL_TAG = re.compile(
    r"<\|?/?tool_call\|?>.*?<\|?/?tool_call\|?>",
    re.DOTALL,
)


def strip_tool_call_tags(message: str) -> str:
    if not message:
        return message
    return _TOOL_CALL_TAG.sub("", message).strip()


def parse_response(message: str) -> str:
    return strip_tool_call_tags(message)
