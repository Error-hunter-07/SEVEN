"""PR 25 review regressions. Synthetic inputs only, no providers or devices."""

import json
import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from Database import local_db
from Database import personal_items_db_client as items
from Database.agent import agent_turns_db_client as turns
from LLMEngine import agent_turn_service as agent
from Runtime import reminders
from ToolCalling import execution
from ToolCalling.permissions import approver
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
from ToolCalling.tool_executor import execute_tool_calls
from ToolCalling.tool_result import ToolResult
from Tools import documents, extensions, productivity, workflows


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import threading

    monkeypatch.setattr(local_db, "DB_PATH", str(tmp_path / "review.db"))
    monkeypatch.setattr(local_db, "_schema_ready", False)
    monkeypatch.setattr(local_db, "_local", threading.local())
    monkeypatch.setattr(documents, "ROOT", tmp_path)
    monkeypatch.setattr(agent.prompt_builder, "build_dynamic_context", lambda _: "")
    monkeypatch.setattr(agent.extraction_worker, "queue_turn", lambda *a: None)
    for tool in registry.list_tools():
        if tool.capability.startswith("extension."):
            monkeypatch.setattr(tool, "enabled", False)
    for group in extensions.GROUPS:
        extensions.configure(
            registry, {"kind": "group", "group": group, "enabled": True}
        )
    token = approver.set(
        lambda r: (
            r.name
            in {
                "run_routine",
                "create_routine",
                "list_items",
                "pomodoro_start",
                "get_daily_briefing",
                "read_pdf",
                "get_file_metadata",
                "create_checklist",
            }
        )
    )
    try:
        yield
    finally:
        approver.reset(token)
        if getattr(local_db._local, "conn", None) is not None:
            local_db._local.conn.close()


def call(name, **kwargs):
    return {
        "id": uuid4().hex,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(kwargs)},
    }


def run(name, **kwargs):
    request = call(name, **kwargs)
    tid = turns.create_turn(uuid4().hex, name)
    response = execute_tool_calls(
        native_tool_calls=[request], turn_id=tid, allowed_tool_names={name}
    )
    return json.loads(response[request["id"]])


def test_note_ids_never_refer_to_new_notes():
    old = productivity.create_note("old").record_id
    workflows.delete_note(int(old))
    new = productivity.create_note("new").record_id
    assert new != old, "A stale delete now targets the replacement"


def test_snooze_after_poll_before_claim():
    item = items.add("reminder", "snoozed", time.time() - 5)
    selected = items.due(time.time())
    items.snooze(item, 60)
    delivered = []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(items, "due", lambda now: selected)
        reminders.deliver(
            lambda body: delivered.append(body) or ToolResult("succeeded", "ok")
        )
    assert "snoozed" not in delivered, "The stale poll consumed a future reminder"


def test_recurring_schedule_survives_one_failed_notification():
    name = uuid4().hex
    items.add("repeat1", name, time.time() - 5)
    reminders.deliver(lambda body: ToolResult("failed", "simulated refusal"))
    (row,) = items.search(name)
    assert row["state"] == "active" and row["due"] > time.time(), dict(row)


def test_repeated_routine_steps_have_distinct_effects():
    step = {"tool": "pomodoro_start", "arguments": {"minutes": 3}}
    saved = run("create_routine", title="pair", steps=json.dumps([step, step]))
    assert saved["status"] == "succeeded"
    result = run("run_routine", item_id=int(saved["record_id"]))
    assert result["status"] == "succeeded"
    ids = [data["id"] for name, status, data in result["data"]]
    assert len(set(ids)) == 2, ids


def test_routine_checks_invalid_later_step_when_saved():
    steps = [
        {"tool": "pomodoro_start"},
        {"tool": "pomodoro_start", "arguments": {"minutes": 0}},
    ]
    result = run("create_routine", title="invalid", steps=json.dumps(steps))
    assert result["status"] == "failed", result


def test_briefing_reports_declined_weather():
    result = run("get_daily_briefing", city="Delhi")
    assert result["data"]["weather"]["error_code"] == "DENIED"
    assert result["status"] != "succeeded", result


def test_invalid_target_rejected_before_approval():
    seen = []
    token = approver.set(lambda request: seen.append(request.name) or False)
    try:
        result = run("read_pdf", filename="report.pdf", page=0)
    finally:
        approver.reset(token)
    assert not seen and result["error_code"] == "INVALID_ARGUMENTS", (seen, result)


def test_pdf_page_zero_does_not_read_last_page(tmp_path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(tmp_path / "report.pdf")
    result = run("read_pdf", filename="report.pdf", page=0)
    assert result["status"] == "failed", result


def test_zip_with_equal_basenames_round_trips_or_fails_before_writing(tmp_path):
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.txt").write_text(name)
    try:
        documents.compress_files("one/a.txt,two/a.txt", "both.zip")
    except ValueError:
        assert not (tmp_path / "both.zip").exists()
        return
    documents.extract_archive("both.zip", "out")
    assert {p.read_text() for p in (tmp_path / "out").rglob("*.txt")} == {"one", "two"}


def test_lookup_needed_for_named_note_is_routable():
    names = select("delete my note about groceries", registry.list_tools())
    assert {"list_items", "delete_note"} <= names, names


def test_named_window_can_be_discovered_before_closing():
    names = select("close Notepad", registry.list_tools())
    assert {"list_running_apps", "close_application"} <= names, names


def test_list_audio_does_not_introduce_unrequested_writes():
    tools = registry.list_tools()
    initial = select("list_audio_devices", tools)
    after = select("list_audio_devices", tools, completed={"list_audio_devices"})
    assert "switch_audio_device" not in after - initial


def test_large_checklist_keeps_search_results_addressable():
    title = uuid4().hex
    result = run(
        "create_checklist",
        title=title,
        lines="\n".join(str(i) + "x" * 400 for i in range(10)),
    )
    assert result["status"] == "succeeded"
    receipt = run("list_items", query=title)
    assert isinstance(receipt["data"], list), (
        receipt["truncated"],
        type(receipt["data"]),
    )
    assert {str(row["id"]) for row in receipt["data"]} == set(result["data"])


def test_repeated_refusal_is_terminal_for_that_turn():
    seen = []
    token = approver.set(lambda request: seen.append(request.name) or False)
    try:
        responses = [
            {"text": '{"goal":"list tasks"}'},
            {"text": '{"capabilities":["list items"]}'},
            {"native_calls": [call("list_items")]},
            {"native_calls": [call("list_items")]},
            {"text": "DONE"}, {"text": "no results"},
        ]
        agent.AgentTurnService(
            uuid4().hex, complete=Mock(side_effect=responses)
        ).ask_result("list my tasks")
    finally:
        approver.reset(token)
    assert seen == ["list_items"], seen


def test_make_a_note_is_not_a_semantic_save():
    responses = [
        {"text": '{"goal":"save note"}'},
        {"text": '{"capabilities":["create note"]}'},
        {"native_calls": [call("create_note", text="Buy milk")]},
        {"text": "DONE"}, {"text": "Note created."},
    ]
    token = approver.set(lambda request: request.name == "create_note")
    try:
        result = agent.AgentTurnService(
            uuid4().hex, complete=Mock(side_effect=responses)
        ).ask_result("Make a note to buy milk")
    finally:
        approver.reset(token)
    assert ("create_note", "succeeded") in result.actions
    assert result.status == "completed" and "Note created" in result.text, (
        result.status,
        result.text,
    )


def test_non_sse_fallback_does_not_return_private_thinking():
    from LLMEngine.chat_stream import collect

    payload = {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"content": "<think>private</think>answer"},
            }
        ]
    }
    response = SimpleNamespace(
        headers={"Content-Type": "application/json"}, json=lambda: payload
    )
    result = collect(response, lambda _: None)
    assert result["choices"][0]["message"]["content"] == "answer"


def test_elapsed_deadline_checked_between_routine_steps(monkeypatch):
    routine = workflows.create_routine("slow", json.dumps([{"tool": "list_items"}] * 2))
    elapsed = [0.0]
    monkeypatch.setattr(execution, "monotonic", lambda: elapsed[0])
    visited = []

    def step(name, args):
        visited.append(name)
        elapsed[0] += 121
        return {"status": "succeeded", "data": []}

    monkeypatch.setattr(workflows, "_step", step)
    run("run_routine", item_id=int(routine.record_id))
    assert visited == ["list_items"], visited


def test_invalid_screenshot_path_does_not_capture(monkeypatch):
    from Tools import vision

    grab = Mock()
    monkeypatch.setattr(vision, "_grab", grab)
    token = approver.set(lambda request: request.name == "capture_screen")
    try:
        result = run("capture_screen", filename="wrong.txt")
    finally:
        approver.reset(token)
    assert result["status"] == "failed"
    grab.assert_not_called()


def test_workflow_read_data_is_absent_from_persistent_action_receipts():
    name = uuid4().hex
    productivity.create_note(name)
    routine = workflows.create_routine("Read", json.dumps([{"tool": "list_items"}]))
    tid = turns.create_turn(uuid4().hex, "Run a routine")
    result = execute_tool_calls(
        native_tool_calls=[call("run_routine", item_id=int(routine.record_id))],
        allowed_tool_names={"run_routine"},
        turn_id=tid,
    )
    assert name in next(iter(result.values()))
    turns.update_turn_status(tid, "completed")
    from Database.agent.tool_executions_db_client import get_tool_executions

    (receipt,) = get_tool_executions(tid)
    assert name not in receipt["result"]


def test_no_matching_code_is_an_empty_result():
    from Tools import development

    assert not development.search_code("no_match_" + uuid4().hex)


def test_transcript_request_has_a_timeout(monkeypatch):
    import requests

    send = Mock(side_effect=requests.Timeout("intercepted before sending"))
    monkeypatch.setattr(requests.Session, "send", send)
    token = approver.set(lambda r: r.name == "get_youtube_transcript")
    try:
        run("get_youtube_transcript", video_id="abcdefghijk")
    finally:
        approver.reset(token)
    assert send.called
    assert send.call_args.kwargs.get("timeout") is not None


def test_missing_weather_is_unavailable(monkeypatch):
    from Tools import internet

    provider = Mock(side_effect=[b'{"results":[{"latitude":1,"longitude":2}]}', b"{}"])
    monkeypatch.setattr(internet, "_get", provider)
    token = approver.set(lambda r: r.name == "get_weather")
    try:
        result = run("get_weather", city="Example")
    finally:
        approver.reset(token)
    assert provider.call_count == 2
    assert result["status"] != "succeeded", result


def test_nested_steps_count_toward_extension():
    routines = [
        workflows.create_routine(str(i), json.dumps([{"tool": "list_items"}] * 5))
        for i in range(4)
    ]
    responses = [
        {"text": '{"goal":"run routine"}'},
        {"text": '{"capabilities":["run routine"]}'},
        {
            "native_calls": [
                call("run_routine", item_id=int(r.record_id)) for r in routines
            ]
        },
        {"text": "done"},
    ]
    prompts = []
    token = approver.set(
        lambda r: prompts.append(r.name) or r.name in {"run_routine", "list_items"}
    )
    try:
        agent.AgentTurnService(
            uuid4().hex, complete=Mock(side_effect=responses)
        ).ask_result("run routine")
    finally:
        approver.reset(token)
    assert "list_items" in prompts
    assert len(prompts) == 21
    assert prompts[-1] == "extend_tool_budget"


def test_malformed_null_arguments_match_native_and_tagged():
    tid = turns.create_turn(uuid4().hex, "list items")
    request = call("list_items")
    request["function"]["arguments"] = "null"
    results = execute_tool_calls(
        native_tool_calls=[request],
        turn_id=tid,
        allowed_tool_names={"list_items"},
        text='<tool_call>{"tool":"list_items","arguments":null}</tool_call>',
    )
    issues = [json.loads(v)["error_code"] for v in results.values()]
    assert issues == ["INVALID_ARGUMENTS", "INVALID_ARGUMENTS"], issues


def test_unknown_external_completion_is_reported_as_uncertain(monkeypatch):
    import subprocess

    from Tools import development

    fake = Mock(side_effect=subprocess.TimeoutExpired(cmd="pytest", timeout=90))
    monkeypatch.setattr(development.subprocess, "run", fake)
    token = approver.set(lambda r: r.name == "run_tests")
    try:
        result = run("run_tests", suite="tools")
    finally:
        approver.reset(token)
    assert fake.called
    assert result["status"] == "unknown", result


def test_website_cards_distinguish_two_different_queries(monkeypatch):
    from Tools import internet

    cards = []
    token = internet.sources.set(cards)
    monkeypatch.setattr(
        internet,
        "_get",
        lambda url, **kw: b'<a class="result__a" href="https://example.org/">Demo</a>',
    )
    try:
        internet.web_search("first")
        internet.web_search("second")
    finally:
        internet.sources.reset(token)
    assert len(cards) == 2 and cards[0] != cards[1]
    assert cards[0]["url"] == "https://example.org/", cards


def test_code_only_reply_does_not_become_a_voice_error(monkeypatch):
    import sys
    import threading
    from contextlib import nullcontext

    from Voice import audio

    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(OutputStream=lambda **kw: nullcontext(Mock())),
    )
    events = []
    audio.speak(
        SimpleNamespace(sample_rate=44100),
        "```python\nprint(1)\n```",
        threading.Event(),
        lambda *args: events.append(args),
    )
    assert not any(e[0] == "error" for e in events), events


def test_default_request_omits_disabled_schemas(monkeypatch):
    from LLMEngine import llm_client

    extensions.configure(registry, {"kind": "disable_extensions"})
    mocked = Mock(
        return_value=SimpleNamespace(content="ok", tool_calls=[], finish_reason="stop")
    )
    monkeypatch.setattr(
        llm_client, "completion_client", SimpleNamespace(complete=mocked)
    )
    monkeypatch.setattr(
        llm_client, "prepare_request", lambda messages, *a, **kw: messages
    )
    llm_client.request_completion([{"role": "user", "content": "hello"}])
    sent = {schema["function"]["name"] for schema in mocked.call_args.args[0]["tools"]}
    disabled = {tool.name for tool in registry.list_tools() if not tool.enabled}
    assert not sent & disabled, len(sent & disabled)


def test_pure_exponent_routes_to_the_calculator():
    names = select("2^3", registry.list_tools())
    assert "calculate" in names, names


def test_control_denied_capture_has_no_effect(monkeypatch):
    from Tools import vision

    grab = Mock()
    monkeypatch.setattr(vision, "_grab", grab)
    token = approver.set(lambda _: False)
    try:
        result = run("capture_screen", filename="sample.png")
    finally:
        approver.reset(token)
    assert result["error_code"] == "DENIED"
    grab.assert_not_called()


def test_control_retry_same_routine_does_not_duplicate_timer():
    saved = workflows.create_routine("one", json.dumps([{"tool": "pomodoro_start"}]))
    tid = turns.create_turn(uuid4().hex, "Run a routine")
    for _ in range(2):
        request = call("run_routine", item_id=int(saved.record_id))
        result = execute_tool_calls(
            native_tool_calls=[request], turn_id=tid, allowed_tool_names={"run_routine"}
        )
        assert json.loads(result[request["id"]])["status"] == "succeeded"
    assert len(items.search("Focus interval complete")) == 1


def test_note_changed_during_prompt():
    note_id = int(productivity.create_note("first revision").record_id)

    def decide(request):
        assert "first revision" in request.target
        workflows.update_note(note_id, "replacement")
        return True

    token = approver.set(decide)
    try:
        assert run("delete_note", item_id=note_id)["status"] == "failed"
        assert items.note_body(note_id) == "replacement"
    finally:
        approver.reset(token)


def test_interrupted_repeat_preserves_next_due_after_reopen():
    item = items.add("repeat7", "weekly", time.time() - 20 * 86400)
    delivery, body = items.claim(items.due(time.time())[0], time.time())
    assert delivery != item
    assert body == "weekly"
    local_db.get_connection().close()
    local_db._local.conn = None
    assert items.search("weekly")[0]["due"] > time.time()
    assert items.search(f"Reminder #{item}")[0]["state"] == "unknown"
    assert not items.due(time.time())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Snooze my reminder", {"snooze_reminder", "list_items"}),
        ("List my routines", {"list_items"}),
        ("Compare these two images", {"compare_images"}),
        ("मेरा नोट हटाओ", {"delete_note", "list_items"}),
    ],
)
def test_natural_selection(text, expected):
    assert expected <= select(text, registry.list_tools())


@pytest.mark.parametrize("enabled", [True, False])
def test_desktop_folder_selection_respects_availability(monkeypatch, enabled):
    # The Windows-only handler is never invoked. Exercise both catalog states
    # on every runner, independent of the host platform.
    monkeypatch.setattr(registry.get_tool("open_folder"), "enabled", enabled)
    selected = select("Open my Desktop", registry.list_tools())
    assert ("open_folder" in selected) is enabled


def test_stalled_caption_does_not_block_subsequent_work():
    from threading import Event

    from Tools.internet import _bounded

    stop = Event()
    try:
        with pytest.raises(TimeoutError):
            _bounded(lambda: stop.wait(3), time.monotonic() + 0.05)
        assert run("list_items")["status"] == "succeeded"
    finally:
        stop.set()


@pytest.mark.parametrize(
    ("status", "seconds", "expected"),
    [("PLAYING", 3, 23), ("PAUSED", 3, 13), ("PLAYING", 80, 30)],
)
def test_media_seek_accounts_for_report_age(status, seconds, expected):
    from datetime import datetime, timedelta, timezone

    from Tools.media import _seek_position

    now = datetime.now(timezone.utc)
    timeline = SimpleNamespace(
        position=timedelta(seconds=10),
        last_updated_time=now - timedelta(seconds=5),
        min_seek_time=timedelta(),
        max_seek_time=timedelta(seconds=30),
    )
    player = SimpleNamespace(
        playback_status=SimpleNamespace(name=status), playback_rate=2
    )
    assert _seek_position(timeline, player, seconds, now) == expected


def test_desktop_permission_group_protocol(monkeypatch, tmp_path):
    from contextlib import nullcontext
    from io import StringIO

    from Runtime.desktop import serve
    from ToolCalling.approval import Grants

    monkeypatch.setattr(
        "ToolCalling.approval.Grants", lambda: Grants(tmp_path / "test-grants")
    )
    output = StringIO()
    commands = [
        {"kind": "disable_extensions"},
        {"kind": "group", "group": "documents", "enabled": True},
        {"kind": "group", "group": "documents", "enabled": "false"},
        {"kind": "disable_extensions"},
    ]
    serve(
        lambda **kw: nullcontext(None),
        StringIO(chr(10).join(map(json.dumps, commands))),
        output,
    )
    off, on, error, reset = map(json.loads, output.getvalue().splitlines()[1:])
    assert "read_pdf" not in off["tools"] and "read_pdf" in on["tools"]
    assert error["kind"] == "error" and "read_pdf" not in reset["tools"]


def test_pagination_stays_below_cursor():
    for i in range(12):
        productivity.create_note(f"row {i}")
    first = productivity.list_items()
    second = productivity.list_items(before_id=first[-1]["id"])
    assert len(first) == 10 and len(second) == 2
    assert all(row["id"] < first[-1]["id"] for row in second)


def test_mixed_memory_intent():
    from MemoryManagement.semantic_memory.memory_promotion_policy import (
        is_explicit_request,
    )

    assert not is_explicit_request("Make a note to buy milk")
    assert is_explicit_request("Make a note to buy milk and remember I like tea")
    assert not is_explicit_request(
        "Remember this only for this chat and save my preference"
    )


def test_upgrade_failed_series_without_replaying():
    item = items.add("repeat1", "legacy series", time.time() - 86405)
    items.transition(item, "active", "failed")
    items.restore_series(time.time())
    items.restore_series(time.time())
    assert items.search("legacy series")[0]["due"] > time.time()
    (occurrence,) = items.search(f"Reminder #{item}")
    assert occurrence["state"] == "failed"
    assert not items.due(time.time())


@pytest.mark.parametrize("scenario", ["success", "redirect", "deny"])
def test_news_session_no_repeat_approval(monkeypatch, scenario):
    from Runtime.desktop import turn
    from Tools import internet

    requests = []

    def feed(url, **params):
        requests.append(params)
        if scenario == "redirect":
            raise ValueError("Source unavailable or redirected")
        rows = "".join(
            f"<item><title>Headline {i}</title><link>https://news.google.com/rss/articles/{i}{'a' * 850}</link></item>"
            for i in range(3)
        )
        return f"<rss><channel>{rows}</channel></rss>".encode()

    monkeypatch.setattr(internet, "_get", feed)
    prompt = Mock(return_value=scenario != "deny")
    token = approver.set(prompt)
    model = Mock(side_effect=[
        {"text": '{"goal":"latest news"}'},
        {"text": '{"capabilities":["read news"]}'},
        {"text": "Headline 0, Headline 1, Headline 2"},
    ])
    service = agent.AgentTurnService(uuid4().hex, complete=model)
    events = []
    try:
        for text in (
            "whats on the news today seven?",
            "what was the result of the news",
        ):
            turn(service, text, lambda **e: events.append(e))
    finally:
        approver.reset(token)
    first, second = [e for e in events if e["kind"] == "reply"]
    assert model.call_count == (3 if scenario == "success" else 2)
    assert all(not c.kwargs["use_tools"] for c in model.call_args_list)
    prompt.assert_called_once()
    assert not second["sources"]
    if scenario == "deny":
        assert not requests and "declined" in second["text"]
    else:
        assert requests == [
            {"q": "world when:1d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}
        ]
    if scenario == "success":
        assert len(first["sources"]) == 3
        assert first["status"] == "completed" and "Headline 2" in first["text"]
        assert second["text"] == first["text"]
    else:
        assert first["status"] == "partial" and not first["sources"]
        assert "Headline" not in second["text"]


@pytest.mark.parametrize("decision", [True, False, "disconnect"])
def test_limit_pauses_before_21_and_preserves_per_call_consent(decision):
    names = []

    def decide(req):
        names.append(req.name)
        if req.name == "extend_tool_budget":
            if decision == "disconnect":
                raise ConnectionError
            return decision
        return True

    token = approver.set(decide)
    try:
        calls = [call("list_items", query=str(i)) for i in range(22)]
        results = execute_tool_calls(native_tool_calls=calls, turn_id=uuid4().hex)
    finally:
        approver.reset(token)
    assert names[:20] == ["list_items"] * 20
    assert names[20] == "extend_tool_budget"
    assert names[21:] == (["list_items"] * 2 if decision is True else [])
    assert json.loads(results[calls[20]["id"]])["status"] == (
        "succeeded" if decision is True else "failed"
    )


def test_extension_resumes_same_loop():
    from LLMEngine.agent_loop import run_agent_loop

    turns_seen = []

    def complete(messages, **opts):
        turns_seen.append(len(messages))
        if len(turns_seen) == 22:
            return {"text": "All done"}
        return {"native_calls": [call("list_items", query=str(len(turns_seen)))]}

    def execute(**kwargs):
        return {kwargs["native_tool_calls"][0]["id"]: "ok"}

    ask = Mock(return_value=True)
    token = approver.set(ask)
    try:
        with execution.turn_scope(turn_id="example"):
            result = run_agent_loop([], complete, execute)
    finally:
        approver.reset(token)
    ask.assert_called_once()
    assert ask.call_args.args[0].name == "extend_tool_budget"
    assert result.final_text == "All done" and result.tool_iterations == 21
    assert turns_seen[-1] > turns_seen[19]


@pytest.mark.parametrize(
    "enabled,consent", [(True, True), (True, False), (False, False)]
)
def test_current_game_uses_approved_web_evidence(monkeypatch, enabled, consent):
    from Tools import internet

    query = "what is today's free game at epic games store seven?"
    monkeypatch.setattr(registry.get_tool("web_search"), "enabled", enabled)
    fake = Mock(
        return_value=b'<div class="result"><a class="result__a" href="https://example.org/">Offer</a><div class="result__snippet">Sample evidence</div></div>'
    )
    monkeypatch.setattr(internet, "_get", fake)
    prompt = Mock(return_value=consent)
    token = approver.set(prompt)
    model = Mock(return_value={"text": "Based on the results."})
    try:
        result = agent.AgentTurnService(uuid4().hex, complete=model).ask_result(query)
    finally:
        approver.reset(token)
    assert prompt.call_count == int(enabled)
    if enabled:
        assert prompt.call_args.args[0].name == "web_search"
    if consent:
        fake.assert_called_once()
        assert "Sample evidence" in model.call_args.args[0][-1]["content"]
        assert model.call_args.kwargs["use_tools"] is False
        assert result.status == "completed"
    else:
        fake.assert_not_called()
        assert model.call_count == (2 if enabled else 0)
        assert ("declined" if enabled else "Permissions") in result.text
