"""Enforce production dependencies without importing model or database services."""
import ast
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DATABASE = ROOT / "Database"
SCHEMA = DATABASE / "local_db.py"
PACKAGES = ("Database", "GlobalHelpers", "KnowledgeGraph", "LLMEngine", "MemoryManagement",
            "PromptBuilder", "Runtime", "SessionManager", "ToolCalling", "Tools", "VectorDBClient")
MODULES = {path: ast.parse(path.read_text(encoding="utf-8-sig"))
           for name in PACKAGES for path in (ROOT / name).rglob("*.py")}


def test_schema_and_table_client_ownership():
    schema = SCHEMA.read_text(encoding="utf-8")
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", schema))
    assert tables
    for table in tables:
        clients = list(DATABASE.rglob(f"{table}_db_client.py"))
        assert len(clients) == 1, (table, clients)
        assert f"def _ensure_{table}_schema(" in schema
        assert re.search(rf'\("{table}",\s*_ensure_{table}_schema\)', schema)

    for path, tree in MODULES.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            sql = node.value.strip()
            if re.match(r"CREATE\s+(?:UNIQUE\s+)?(?:INDEX|TABLE)\s", sql, re.I):
                assert path == SCHEMA, (path, node.lineno)
            write = re.match(r"(?:INSERT (?:OR \w+ )?INTO|DELETE FROM|UPDATE) (\w+)\b", sql, re.I)
            if write and write[1] in tables:
                assert path.name == f"{write[1]}_db_client.py", (path, node.lineno)


def test_database_and_vector_boundaries():
    for path, tree in MODULES.items():
        for node in ast.walk(tree):
            if DATABASE in path.parents and isinstance(node, (ast.ImportFrom, ast.Import)):
                modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                for module in modules:
                    assert module.split(".")[0] not in {
                        "LLMEngine", "MemoryManagement", "SessionManager", "Tools", "ToolCalling", "Runtime"
                    }, (path, module)
            if not isinstance(node, ast.Attribute):
                continue
            if node.attr == "_collection":
                assert path == ROOT / "VectorDBClient" / "chroma_client.py", path
            if DATABASE not in path.parents:
                assert node.attr not in {"get_connection", "executemany", "executescript"}, (path, node.lineno)
        if DATABASE not in path.parents:
            for call in ast.walk(tree):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "execute" and call.args):
                    argument = call.args[0]
                    assert not isinstance(argument, (ast.Constant, ast.JoinedStr)), (path, call.lineno)


def test_persistent_tool_policies():
    from ToolCalling.tool_catalog import registry
    from ToolCalling.execution_policies.sqlite_write_policy import SQLiteWritePolicy
    from ToolCalling.execution_policies.vector_write_policy import VectorWritePolicy

    assert isinstance(registry.get_tool("add_scratchpad_memory_update").execution_policy, SQLiteWritePolicy)
    assert isinstance(registry.get_tool("store_semantic_memory").execution_policy, VectorWritePolicy)
