"""Eligibility rules shared by extraction, explicit saves and reflection review."""
import re

_TEMPORARY = re.compile(
    r"\b(?:for (?:this|the current) (?:session|task|chat|answer|response|turn|conversation)"
    r"|just (?:for )?(?:now|today|this once)|today only|temporarily|session.only"
    r"|(?:never|do not) (?:remember|save|store)|don't (?:remember|save|store)|off the record)\b", re.I)
_EXPLICIT = re.compile(r"\b(?:remember|memorize|memorise|store|save|keep in mind|make a note)\b", re.I)


def is_temporary_instruction(text):
    return bool(_TEMPORARY.search(text))


def is_explicit_request(query):
    return (bool(re.match(r"^\s*(?:(?:please|can you|could you|will you)\s+)*(?:remember|memorize|memorise|store|save|keep in mind|make a note)\b", query, re.I))
            and not is_temporary_instruction(query))


def is_eligible_for_promotion(text, source, scope="user"):
    if source not in {"conversation", "llm_tool_call", "reflection_consolidation"}:
        return False
    return (scope in {"user", "project"} and bool(text.strip())
            and not text.rstrip().endswith("?") and not is_temporary_instruction(text))
