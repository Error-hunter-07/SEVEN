"""Opt-in tool groups. Enabling visibility never grants execution."""

import inspect
from importlib import import_module

from ToolCalling.execution_policies.external import ExternalAction
from ToolCalling.execution_policies.sqlite_write_policy import SQLiteWritePolicy
from ToolCalling.tool_definition import Tool

GROUPS = [
    "development",
    "vision",
    "workflows",
    "documents",
    "media",
    "windows",
    "internet",
]


def expose(tags, effect="read"):
    def decorate(fn):
        fn.spec = (tags.split("|"), effect)
        return fn

    return decorate


def install(registry):
    for group in GROUPS:
        module = import_module("Tools." + group)
        for fn in vars(module).values():
            if (
                not inspect.isfunction(fn)
                or fn.__module__ != module.__name__
                or not hasattr(fn, "spec")
            ):
                continue
            tags, effect = fn.spec
            params = {k: k.replace("_", " ") for k in inspect.signature(fn).parameters}
            registry.register(
                Tool(
                    fn.__name__,
                    fn.__doc__,
                    params,
                    fn,
                    (
                        SQLiteWritePolicy()
                        if group == "workflows" and fn.__name__ != "run_routine"
                        else ExternalAction()
                    )
                    if effect != "read"
                    else None,
                    domain=group,
                    capability="extension." + effect,
                    timeout_seconds=120
                    if group in ("vision", "workflows", "development")
                    else 15,
                    enabled=False,
                    tags=tuple(tags),
                )
            )


def configure(registry, request):
    groups = {
        g: [
            t
            for t in registry.list_tools()
            if t.domain == g and t.capability.startswith("extension.")
        ]
        for g in GROUPS
    }
    if request["kind"] == "disable_extensions":
        for tools in groups.values():
            for tool in tools:
                tool.enabled = False
    if request["kind"] == "group":
        enabled = request["enabled"]
        if type(enabled) is not bool:
            raise ValueError("Expected a switch")
        for tool in groups[request["group"]]:
            tool.enabled = enabled
    return [
        {
            "tools": [t.name for t in tools],
            "name": g,
            "enabled": any(t.enabled for t in tools),
            "count": len(tools),
        }
        for g, tools in groups.items()
    ]
