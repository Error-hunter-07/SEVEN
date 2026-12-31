"""Session controls use the actual desktop protocol without touching user grants."""
import json
from contextlib import nullcontext
from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from Runtime.desktop import serve
from ToolCalling.approval import Grants
from ToolCalling.tool_catalog import registry
from Tools import integrations


def test_revoke_exact_target(tmp_path):
    grants = Grants(tmp_path / "permissions.json")
    for scope in ("always", "session"):
        req = SimpleNamespace(name="open_folder", capability="folder.open",
                              target=scope, expires=float("inf"))
        assert grants.decide(req, lambda *_: scope)
    rows = {row["scope"]: row for row in grants.entries()}
    assert len(Grants(grants.path).entries()) == 1
    grants.revoke(rows["Always"]["id"])
    assert not Grants(grants.path).entries()
    assert grants.entries()[0]["target"] == "session"
    grants.reset()
    assert not grants.entries()


def test_permissions_and_wikipedia(monkeypatch, tmp_path):
    from LLMEngine.agent_turn_service import AgentTurnService
    from ToolCalling.tool_executor import execute_tool_calls

    grants = Grants(tmp_path / "grants")
    monkeypatch.setattr("ToolCalling.approval.Grants", lambda: grants)
    monkeypatch.setattr(integrations, "_session_online", False)
    wiki = registry.get_tool("search_wikipedia")
    monkeypatch.setattr(wiki, "enabled", False)
    service = AgentTurnService(uuid4().hex, complete=Mock(side_effect=AssertionError))
    query = "search wikipedia about Saturn"
    assert "Permissions" in service._run_turn(query, None, None).final_text
    events = StringIO()
    serve(lambda **kw: nullcontext(None), StringIO(
        '{"kind":"chat","text":"/permissions"}\n{"kind":"wikipedia","enabled":true}\n'), events)
    ready, reply, state = events.getvalue().splitlines()
    assert json.loads(reply)["status"] == "completed"
    assert json.loads(state)["online"] is True

    class Response:
        status_code = 200

        def iter_content(self, _):
            yield b'{"query":{"pages":{"1":{"title":"Saturn","extract":"Planet","fullurl":"example"}}}}'

    get = Mock(return_value=nullcontext(Response()))
    monkeypatch.setattr(integrations.requests, "get", get)

    def dispatch(**kwargs):
        return execute_tool_calls(turn_id=uuid4().hex, **kwargs)

    service.complete = Mock(return_value={"text": "Saturn is a Planet."})
    with grants.bind(lambda *_: "deny"):
        assert service._run_turn(query, None, dispatch).status == "partial"
    get.assert_not_called()
    prompt = Mock(return_value="once")
    with grants.bind(prompt):
        result = service._run_turn(query, None, dispatch)
    assert "Planet" in result.final_text
    assert prompt.call_args.args[1] is False
    assert get.call_args.kwargs["params"]["gsrsearch"] == "Saturn"


@pytest.mark.parametrize("delete", [["2"], ["2", "2"], ["1"], ["3"], []])
def test_validate_reflection_partition(monkeypatch, delete):
    from SessionManager import reflection_consolidation as rc
    db = rc.working_memory_db_client
    rows = [(uuid4().hex, None, None, {"directive": "example"}) for _ in range(2)]
    monkeypatch.setattr(db, "get_by_type", lambda *_: rows)
    remove = Mock()
    monkeypatch.setattr(db, "delete_working_memory", remove)
    result = json.dumps(dict(keep=["1"], delete=delete, promote_to_semantic=[]))
    monkeypatch.setattr(rc.completion_client, "complete", lambda *a, **k: SimpleNamespace(content=result))
    rc.consolidate_reflections("test")
    if delete == ["2"]:
        remove.assert_called_once_with(rows[1][0])
    else:
        remove.assert_not_called()
