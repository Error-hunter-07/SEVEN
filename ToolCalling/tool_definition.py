"""
ToolCalling/tool_definition.py

Base dataclass for all tools exposed to the LLM via the OpenAI-compatible
tool-calling interface. Each Tool has a name, description, parameter schema,
and a Python callable that executes the tool's logic.

The LLM never calls these directly — it emits tool_call JSON (either native
OpenAI-style or via <tool_call> tags for local models), which
ToolCalling/tool_executor.py dispatches to the matching Tool's func via the
ToolCalling/tool_catalog.py registry.
"""

from dataclasses import dataclass
from typing import Callable
from ToolCalling.execution_policies.execution_policy import ExecutionPolicy

@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    func: Callable
    execution_policy: ExecutionPolicy | None = None
    # Registration requires explicit policy metadata even for built-ins.
    domain: str = ""
    capability: str = ""
    tags: tuple[str, ...] = ()
    enabled: bool = True
    timeout_seconds: float = 10.0
    validate: Callable | None = None
