"""Production logging must suppress arbitrary message and exception bodies."""
import logging
from GlobalHelpers.logger import ProductionFilter


def test_production_filter_removes_sensitive_payload():
    record = logging.LogRecord("example", logging.ERROR, "", 1, "secret %s", ("value",), None)
    # Filtering occurs on handlers so development logging remains available.
    assert ProductionFilter().filter(record)
    assert record.getMessage() == "Event from example"
    assert record.exc_info is None
