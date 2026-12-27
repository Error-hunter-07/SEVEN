"""Isolate tests from the user's persisted data and model configuration."""
import os
import tempfile
import sys
from types import ModuleType

import pytest


# Configure isolation before test modules are collected. Import-time database
# constants must never capture the user's application data directory.
_test_directory = tempfile.TemporaryDirectory(prefix="seven-tests-", ignore_cleanup_errors=True)
_previous_data_dir = os.environ.get("SEVEN_DATA_DIR")
os.environ["SEVEN_DATA_DIR"] = _test_directory.name


@pytest.fixture(scope="session", autouse=True)
def isolated_data():
    yield _test_directory.name
    if _previous_data_dir is None:
        os.environ.pop("SEVEN_DATA_DIR", None)
    else:
        os.environ["SEVEN_DATA_DIR"] = _previous_data_dir
    _test_directory.cleanup()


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
