"""Reject invalid graph output before acknowledging queued sessions."""
import pytest


def test_invalid_extraction_is_not_a_success():
    from KnowledgeGraph.entity_extractor import _parse_response
    with pytest.raises(ValueError):
        _parse_response("not json", "session", [])
    assert _parse_response("[]", "session", []) is None
    assert _parse_response('{"entities": "invalid"}', "session", []) is None
    # A valid empty extraction is distinct from malformed output.
    assert _parse_response('{"entities": [], "candidate_relations": []}', "session", []) is not None
