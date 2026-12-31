"""Private, newline-delimited desktop protocol. One command at a time."""
import json
import os
import sys
from pathlib import Path
from datetime import datetime


def memory_receipts(turn_id):
    from Database.agent.tool_executions_db_client import get_tool_executions
    from Database.memory import semantic_write_operations_db_client as journal
    from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory

    for row in get_tool_executions(turn_id):
        if row["name"] != "store_semantic_memory" or row["status"] != "succeeded":
            continue
        op = journal.get(row["id"])
        if not op or op["status"] != "done":
            continue
        versions = semantic_memory.versions(op["memory_id"])
        if not versions:
            continue
        current = versions[0]
        meta = current["metadata"]
        if meta.get("pending_review") or meta.get("superseded_by"):
            continue
        item = {"current": current["text"]}
        if (len(versions) > 1 and op["memory_id"] == row["id"]
                and versions[1]["metadata"].get("superseded_by") == op["memory_id"]):
            item["previous"] = versions[1]["text"]
        yield item


def activity(command):
    from ToolCalling.execution import recent
    from Database.jobs import durable_jobs_db_client as jobs
    from KnowledgeGraph.memory_selector import get_queue_status

    note = ""
    if command["kind"] == "retry":
        note = "Job requeued" if jobs.requeue_dead_job(command["id"]) else "Job no longer failed"
    elif command["kind"] == "sleep":
        from KnowledgeGraph.sleep_scheduler import run_sleep_cycle
        from KnowledgeGraph.constants import MAX_BATCHES_PER_SLEEP
        report = run_sleep_cycle(max_batches=MAX_BATCHES_PER_SLEEP, batch_size=1, print_progress=False)
        note = f"{report.sessions_processed} processed · {report.batches_skipped} skipped"
    running = jobs.running_count()
    return dict(kind="activity", jobs=jobs.dead_jobs(), pending=get_queue_status()[1],
                running=running, note=note, recent=recent())


def turn(service, text, emit):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected a message")
    actions = []

    def progress(event):
        if event.status == "receipt":
            actions.append((event.tool_names[0], event.action))
        elif event.status in {"retrieving", "planning", "generating", "executing", "reviewing",
                              "understanding", "capabilities", "discovering"}:
            emit(kind="progress", stage=event.status, tools=event.tool_names)

    # Scope provisional text to this turn, including exceptional exits.
    from LLMEngine.chat_stream import preview
    from Tools.internet import sources
    cards = []
    card_token = sources.set(cards)
    token = preview.set(lambda value: emit(kind="preview", text=value))
    try:
        result = service.ask_result(text, progress_callback=progress)
    finally:
        preview.reset(token)
        sources.reset(card_token)
    memories = []
    if ("store_semantic_memory", "succeeded") in result.actions:
        try:
            memories = list(memory_receipts(result.turn_id))
        except Exception:
            pass  # Never infer a save from missing evidence.
    for action in result.actions:
        if action not in actions:
            actions.append(action)
    text = result.text or "No response returned."
    # The CLI prepends this exact warning. Keep it in the structured receipt
    # when a separate successful attempt has a verified memory record.
    if (memories and ("store_semantic_memory", "blocked") in actions
            and tuple(result.warnings) == ("Restricted tool: store_semantic_memory",)):
        text = text.removeprefix("Unconfirmed actions: Restricted tool: store_semantic_memory\n")
    emit(kind="reply", text=text, status=result.status,
         actions=actions, memories=memories, sources=cards, warnings=result.warnings,
         persistence=result.persistence_status, turn=result.turn_id)


def serve(application, commands, events):
    def emit(**event):
        print(json.dumps(event), file=events, flush=True)

    with application(require_chroma=True, on_stage=lambda label: emit(kind="startup", label=label)) as service:
        print("SEVEN_READY", file=events, flush=True)
        # A separate reader lets an active turn await an approval.
        from Runtime.approval_channel import Commands
        from ToolCalling.approval import Grants
        grants = Grants()
        channel = Commands(commands, emit)
        for line in channel:
            kind = "chat"
            try:
                request = json.loads(line)
                kind = request["kind"]
                if kind == "chat":
                    if request["text"].strip() == "/permissions":
                        emit(kind="reply", status="completed", text="Open Permissions to manage remembered grants.")
                    elif request["text"].strip() == "/permissions reset":
                        grants.reset()
                        emit(kind="reply", text="Cleared all tool grants.", status="completed")
                    else:
                        with grants.bind(channel.prompt):
                            turn(service, request["text"], emit)
                elif kind == "approval":
                    continue  # Late or replayed response.
                elif kind in {"unblock_site", "disable_extensions", "group", "permissions", "reset_permissions", "revoke", "wikipedia"}:
                    # Trusted app controls only. The model has no grant editor.
                    from ToolCalling.tool_catalog import registry
                    from Tools import integrations
                    wiki = registry.get_tool("search_wikipedia")
                    if kind == "reset_permissions":
                        grants.reset()
                    elif kind == "unblock_site":
                        grants.blocked_sites.discard(request["id"])
                    elif kind == "revoke":
                        grants.revoke(request["id"])
                    elif kind == "wikipedia":
                        wiki.enabled = integrations.set_online(request["enabled"])
                    from Tools.extensions import configure
                    emit(kind="permissions", blocked=sorted(grants.blocked_sites),
                         groups=configure(registry, request), entries=grants.entries(), online=wiki.enabled,
                         tools=[tool.name for tool in registry.list_tools() if tool.enabled])
                elif kind == "hello":
                    from ToolCalling.tool_catalog import registry
                    hour = datetime.now().hour
                    period = "morning" if hour < 12 else "afternoon" if hour < 18 else "evening"
                    name = os.getenv("SEVEN_DISPLAY_NAME") or Path.home().name.title()
                    emit(kind="hello", greeting=f"Good {period}" + (f", {name}" if name else "") + ".",
                         tools=[tool.name for tool in registry.list_tools() if tool.enabled])
                elif kind in {"activity", "retry", "sleep"}:
                    emit(**activity(request))
                elif kind == "resume":
                    emit(kind="resume", text=service.resume(request.get("id") or None, previous_session=True))
                else:
                    raise ValueError("Unknown command")
            except Exception:
                if kind == "chat":
                    emit(kind="reply", status="failed", text="SEVEN could not complete this turn.")
                else:
                    emit(kind="error", command=kind, text="Couldn't complete this operation. Check the logs.")


def main():
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="ascii") as events:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        from Runtime.application import application
        sys.stdin.reconfigure(encoding="utf-8")
        serve(application, sys.stdin, events)


if __name__ == "__main__":
    main()
