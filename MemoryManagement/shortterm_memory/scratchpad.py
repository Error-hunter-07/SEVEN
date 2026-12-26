"""
MemoryManagement/shortterm_memory/scratchpad.py

In-memory scratchpad that tracks planning state, execution context, reflection
notes, tool outputs, and memory update audit trails for the CURRENT turn.
Injected into every system prompt as the highest-priority context block.

No disk persistence — resets completely at session start. The LLM writes to
the scratchpad via tool calls (Tools/scratchpad_tool.py), and
PromptBuilder compiles it into a formatted text block on every turn.

State structure:
  planning:       current_goal, subtasks, completed_subtasks, current_step,
                  next_action
  execution:      active_tool, retry_count, last_error
  reflection:     seven_notes (free-text reasoning)
  tool_outputs:   {tool_name: last_output} audit trail
"""

import json

from .conversation_summarizer import compiled_scratchpad_memory


class Scratchpad:
    def __init__(self):
        self._initialize()

    def _initialize(self):
        self.summary = ""
        self.retrieved_memories = []
        self.memory_updates = []

        self.state = {
            "planning": {
                "current_goal": "",
                "subtasks": [],
                "completed_subtasks": [],
                "current_step": "",
                "next_action": ""
            },
            "execution": {
                "active_tool": "",
                "retry_count": 0,
                "last_error": None,
                "agent_iteration": 0,
                "task_status": "idle",
            },
            "reflection": {
                "seven_notes": ""
            },
            "tool_outputs": {}
        }

    # Agent-loop task lifecycle. These methods keep per-task plan/progress
    # separate from the session summary and memory-update history above.
    def begin_task(self, goal):
        self.state["planning"].update({
            "current_goal": goal,
            "subtasks": [],
            "completed_subtasks": [],
            "current_step": "Plan the task",
            "next_action": "Write an ordered plan to the scratchpad before acting",
        })
        self.state["execution"].update({
            "active_tool": "",
            "retry_count": 0,
            "last_error": None,
            "agent_iteration": 0,
            "task_status": "planning",
        })
        self.state["tool_outputs"].clear()

    def record_agent_progress(self, iteration, status, action="", tool_names=(), results=()):
        # Retain the complete bounded task trace, not just its latest status,
        # so finalization does not erase the evidence from earlier iterations.
        previous = self.state["tool_outputs"].get("agent_loop", {})
        events = list(previous.get("events", [])) if isinstance(previous, dict) else []
        events.append({
            "iteration": iteration,
            "status": status,
            "action": action,
            "tools": list(tool_names),
            "results": [str(result)[:500] for result in results],
        })
        events = events[-16:]

        self.state["execution"]["agent_iteration"] = iteration
        self.state["execution"]["task_status"] = status
        self.state["execution"]["active_tool"] = ", ".join(tool_names)
        # Execution progress is separate from the plan's current and next steps.
        self.state["tool_outputs"]["agent_loop"] = {
            "iteration": iteration,
            "status": status,
            "action": action,
            "tools": list(tool_names),
            "results": [str(result)[:500] for result in results],
            "events": events,
        }

    # Planning methods
    def set_current_goal(self, goal):
        self.state["planning"]["current_goal"] = goal

    def get_current_goal(self):
        return self.state["planning"]["current_goal"]

    def add_subtask(self, subtask):
        self.state["planning"]["subtasks"].append(subtask)

    def get_subtasks(self):
        return self.state["planning"]["subtasks"]

    def mark_subtask_completed(self, subtask):
        if subtask in self.state["planning"]["subtasks"]:
            self.state["planning"]["subtasks"].remove(subtask)
            self.state["planning"]["completed_subtasks"].append(subtask)

    def get_completed_subtasks(self):
        return self.state["planning"]["completed_subtasks"]

    def set_current_step(self, step):
        self.state["planning"]["current_step"] = step

    def get_current_step(self):
        return self.state["planning"]["current_step"]

    def set_next_action(self, action):
        self.state["planning"]["next_action"] = action

    def get_next_action(self):
        return self.state["planning"]["next_action"]

    # Reasoning methods
    def add_seven_note(self, text):
        self.state["reflection"]["seven_notes"] += text + "\n"

    def set_seven_notes(self, notes):
        self.state["reflection"]["seven_notes"] = notes

    def clear_seven_notes(self):
        self.state["reflection"]["seven_notes"] = ""

    def get_seven_notes(self):
        return self.state["reflection"]["seven_notes"]

    def add_conversation_summary(self, summary):
        self.summary = (self.summary + summary + "\n")[-4000:]

    def get_conversation_summary(self):
        return self.summary

    # Execution methods
    def set_active_tool(self, tool):
        self.state["execution"]["active_tool"] = tool

    def get_active_tool(self):
        return self.state["execution"]["active_tool"]

    def add_tool_output(self, tool_name, output):
        self.state["tool_outputs"][tool_name] = str(output)[:2000]

    def get_tool_outputs(self):
        return self.state["tool_outputs"]

    def get_tool_output(self, tool_name):
        return self.state["tool_outputs"].get(tool_name)

    # Context methods
    def add_retrieved_context(self, context):
        self.retrieved_memories.append(context)

    def clear_retrieved_context(self):
        self.retrieved_memories = []

    def add_memory_update(self, memory_type, data, update):
        if update:
            self.memory_updates.append(memory_type + "<update>" + ":" + data)
        else:
            self.memory_updates.append(memory_type + "<insert>" + ":" + data)

    def get_memory_updates(self):
        return self.memory_updates

    def clear_memory_updates(self):
        self.memory_updates = []

    # Robustness methods
    def increment_retry_count(self):
        self.state["execution"]["retry_count"] += 1

    def get_retry_count(self):
        return self.state["execution"]["retry_count"]

    def reset_retry_count(self):
        self.state["execution"]["retry_count"] = 0

    def set_last_error(self, error):
        self.state["execution"]["last_error"] = error

    def get_last_error(self):
        return self.state["execution"]["last_error"]

    def clear_last_error(self):
        self.state["execution"]["last_error"] = None

    def reset(self):
        self._initialize()


from contextvars import ContextVar

scratchpad = Scratchpad()
active_pad = ContextVar("active_pad", default=scratchpad)


def get_compiled_memory():
    scratchpad = active_pad.get()
    return "\n".join(scratchpad.retrieved_memories)[-4000:] + "\n" + compiled_scratchpad_memory(
        # Planning
        current_goal=scratchpad.get_current_goal(),
        subtasks=scratchpad.get_subtasks(),
        completed_subtasks=scratchpad.get_completed_subtasks(),
        current_step=scratchpad.get_current_step(),
        next_action=scratchpad.get_next_action(),
        # Reasoning
        summary=scratchpad.get_conversation_summary(),
        seven_notes=scratchpad.get_seven_notes(),
        # Execution
        active_tool=scratchpad.get_active_tool(),
        tool_outputs=scratchpad.get_tool_outputs(),
        # Memory
        memory_updates=scratchpad.get_memory_updates(),
        # Robustness
        retry_count=scratchpad.get_retry_count(),
        last_error=scratchpad.get_last_error()
    )


def clear_scratchpad():
    scratchpad.reset()
