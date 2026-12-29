"""Scoped extensions share one registration path for external effects."""
from .tool_definition import Tool
from .execution_policies.external import ExternalAction
from Tools import workspace


def register(registry):
    def add(module, fn, capability, description, tags, *, write=False, enabled=True, **params):
        registry.register(Tool(fn.__name__, description, params, fn,
                               ExternalAction() if write else None,
                               domain=capability.split(".")[0], capability=capability,
                               tags=tuple(tags.split("|")), enabled=enabled, validate=module.validate))

    add(workspace, workspace.list_directory, "filesystem.read", "List SEVEN workspace text files.",
        "files|workspace|directory|फाइलें")
    add(workspace, workspace.read_file, "filesystem.read", "Read one SEVEN workspace text file.",
        "file|txt|md|फाइल", filename="Plain .txt or .md filename")
    add(workspace, workspace.create_file, "filesystem.write", "Create a new SEVEN workspace file without overwrite.",
        "file|txt|md|फाइल", write=True, filename="Plain .txt or .md filename", text="Up to 2000 characters")
