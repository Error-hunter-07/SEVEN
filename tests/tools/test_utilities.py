"""Representative utility calls and invalid boundary cases."""
import pytest
from Tools import utilities as u, system_info as s
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry


def test_utility_contracts(monkeypatch):
    assert u.calculate("-(3+2)^2") == -25
    assert u.convert_units(32, "F", "C") == 0
    assert u.convert_units(1, "GiB", "MB") == pytest.approx(1073.741824)
    assert u.get_datetime("Asia/Kolkata")["datetime"].endswith("+05:30")
    with pytest.raises(ValueError):
        u.convert_units(1, "kg", "m")
    monkeypatch.setattr(s.psutil, "sensors_battery", lambda: None)
    assert s.get_battery_status().error_code == "UNAVAILABLE"


@pytest.mark.parametrize("expr", ["2^999", "open()", "1/0", "1<<4", "9"*181])
def test_invalid(expr):
    with pytest.raises(ValueError):
        u.calculate(expr)


def test_multidomain():
    selected = select("बैटरी और समय and 4*8", registry.list_tools())
    assert {"get_battery_status","get_datetime","calculate"} <= selected
