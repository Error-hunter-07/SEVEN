"""Isolate tests from the user's persisted data and model configuration."""
import os
import tempfile
import sys
from types import ModuleType

import pytest


@pytest.fixture(scope="session", autouse=True)
def isolated_data():
    with tempfile.TemporaryDirectory(prefix="seven-tests-", ignore_cleanup_errors=True) as directory:
        previous = os.environ.get("SEVEN_DATA_DIR")
        os.environ["SEVEN_DATA_DIR"] = directory
        yield directory
        if previous is None:
            os.environ.pop("SEVEN_DATA_DIR", None)
        else:
            os.environ["SEVEN_DATA_DIR"] = previous


@pytest.fixture(scope="session", autouse=True)
def no_live_chroma():
    # Unit and smoke tests exercise the local interfaces without downloading
    # embeddings or opening the user's persistent vector store.
    from unittest.mock import patch

    stub = ModuleType("Database.chroma_db")
    stub.semantic_memory_db = None
    stub.episodic_memory_db = None
    stub.wait_for_chroma = lambda timeout=120: False
    with patch.dict(sys.modules, {"Database.chroma_db": stub}):
        yield
