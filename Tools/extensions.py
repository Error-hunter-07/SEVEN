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
    # Rendering has a separate opt-in from ordinary HTTP reads.
    "browser",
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
                    else 20 if group == "browser" else 15,
                    validate=validate,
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


def validate(name, args):
    """Reject malformed extension calls before consent, without opening input devices."""
    import re
    from urllib.parse import urlsplit

    from . import documents
    from .productivity import validate as validate_item

    for key, value in args.items():
        if isinstance(value, str) and (
            len(value) > 4096 or (not value.strip() and key not in {"city", "query"})
        ):
            raise ValueError("Invalid text")
        if key in {"page", "line", "row", "item_id"} and not 1 <= value < 2**63:
            raise ValueError("Use positive indices")
        if key in {"minutes", "text", "item_id", "at"}:
            validate_item(name, {key: value})
        if key in {"source", "destination", "archive", "first", "second"} or (
            key == "filename" and name not in {"git_diff", "git_blame"}
        ):
            documents._path(value)
    if name in {
        "capture_window",
        "capture_screen",
        "read_pdf",
        "read_excel",
        "read_docx",
    }:
        suffix = {"read_pdf": ".pdf", "read_excel": ".xlsx", "read_docx": ".docx"}.get(
            name, ".png"
        )
        if not args["filename"].lower().endswith(suffix):
            raise ValueError("Incorrect file type")
        if name.startswith("capture") and documents._path(args["filename"]).exists():
            raise ValueError("Destination exists")
    if name == "compress_files":
        documents._archive_inputs(**args)
    if name == "create_folder":
        documents._path(args["name"], True)
    if name == "extract_archive":
        documents._path(args["folder"], True)
    if name in {"copy_file", "move_file", "rename_file"}:
        documents._pair(**args)
    if name == "create_checklist":
        lines = [line.strip() for line in args["lines"].splitlines() if line.strip()]
        if not 1 <= len(lines) <= 10 or any(
            len(line) + len(args["title"]) + 2 > 500 for line in lines
        ):
            raise ValueError("Invalid checklist")
    if name == "docker_logs" and not re.fullmatch(
        "[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", args["container"]
    ):
        raise ValueError("Invalid container")
    if name == "search_code" and len(args["query"].strip()) < 3:
        raise ValueError("Search too short")
    if name == "get_public_holidays" and not re.fullmatch(
        "[a-zA-Z]{2}", args["country"]
    ):
        raise ValueError("Use two-letter country")
    if name == "convert_currency" and not all(
        re.fullmatch("[a-zA-Z]{3}", args[k]) for k in ("base", "target")
    ):
        raise ValueError("Use three-letter currencies")
    if name == "create_routine":
        if len(args["steps"]) > 1000 or len(args["title"]) > 80:
            raise ValueError("Routine too long")
        from .workflows import _steps

        try:
            list(_steps(args["steps"]))
        except (KeyError, TypeError, AttributeError) as e:
            raise ValueError("Malformed steps") from e
    if name == "get_weather" and not args["city"].strip():
        raise ValueError("City required")
    if name == "browse_page":
        # Syntax only here. DNS and Chromium must wait for the permission gate.
        from .browser_worker import validate_url

        validate_url(args["url"])
    if name == "read_webpage":
        u = urlsplit(args["url"])
        if (
            not u.hostname
            or u.scheme != "https"
            or u.username is not None
            or u.port not in (None, 443)
        ):
            raise ValueError("Public HTTPS required")
    if name == "get_youtube_transcript" and not re.fullmatch(
        "[A-Za-z0-9_-]{11}", args["video_id"]
    ):
        raise ValueError("Invalid video")
    if name == "run_tests" and args["suite"] not in {"tools", "agent", "voice"}:
        raise ValueError("Unknown suite")
    if (
        args.get("offset", 0) < 0
        or args.get("days", 1) not in (1, 7)
        or not 1 <= args.get("port", 1) <= 65535
        or not (5 if name == "set_brightness" else 0) <= args.get("percent", 50) <= 100
        or (name == "schedule_shutdown" and args["minutes"] > 1440)
    ):
        raise ValueError("Out of range")
