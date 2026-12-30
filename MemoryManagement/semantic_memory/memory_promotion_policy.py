"""Eligibility rules shared by extraction, explicit saves and reflection review."""
import re

_TEMPORARY = re.compile(
    r"\b(?:for (?:this|the current) (?:session|task|chat|answer|response|turn|conversation)"
    r"|just (?:for )?(?:now|today|this once)|today only|temporarily|session.only"
    r"|(?:never|do not) (?:remember|save|store)|don't (?:remember|save|store)|off the record)\b", re.I)
_EXPLICIT = re.compile(
    r"^\s*(?:(?:please|can you|could you|will you)\s+)*"
    r"(?:remember|memorize|memorise|keep in mind"
    r"|(?:store|save)\s+(?:that|my preference|this fact|this memory|.*\bin (?:your )?memory))\b",
    re.I,
)


def is_temporary_instruction(text):
    return bool(_TEMPORARY.search(text))


def is_explicit_request(query):
    if is_temporary_instruction(query):
        return False
    if not re.search(r"(?i)\b(?:make|create|write) (?:a )?note\b",query):
        return bool(_EXPLICIT.match(query))
    clauses = re.split(r"(?i)\s+(?:and|also)\s+(?:also\s+)?",query)
    return any(_EXPLICIT.match(clause) and not is_temporary_instruction(clause) for clause in clauses)


def is_eligible_for_promotion(text, source, scope="user"):
    if source not in {"conversation", "llm_tool_call", "reflection_consolidation"}:
        return False
    return (scope in {"user", "project"} and bool(text.strip())
            and not text.rstrip().endswith("?") and not is_temporary_instruction(text))
