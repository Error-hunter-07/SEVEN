"""Register and look up tools independently of the application catalog."""
from .tool_definition import Tool


class ToolRegistry:

    def __init__(self):
        self.tools = {}

    def register_tool(self, tool: Tool):
        if not tool.name or tool.name in self.tools:
            raise ValueError("Duplicate or empty tool name")
        # Fail closed when a new handler has no reviewed capability.
        from .permissions import CAPABILITIES
        if not tool.domain or tool.capability not in CAPABILITIES:
            raise ValueError("Missing domain or unknown capability")
        self.tools[tool.name] = tool

    def register(self, tool: Tool):
        self.register_tool(tool)

    def get_tool(self, name):
        return self.tools.get(name)

    def list_tools(self):
        return list(self.tools.values())
