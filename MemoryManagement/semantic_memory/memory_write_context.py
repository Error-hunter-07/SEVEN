"""Optional stable Chroma identity for a journaled tool operation."""
from contextvars import ContextVar

execution_id = ContextVar("semantic_execution_id", default=None)

source_time = ContextVar("semantic_source_time", default=None)
