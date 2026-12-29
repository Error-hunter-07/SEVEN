"""Only plain text files in a temporary scoped workspace may be touched."""
import pytest
from Tools import workspace as w


@pytest.mark.parametrize("name", ["../x.txt", "CON.txt", "C:alt.txt", "x.cmd", ".env", "/x.md"])
def test_invalid_paths(name):
    with pytest.raises(ValueError):
        w.validate("", {"filename":name})


def test_create_read_and_collision(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "ROOT", tmp_path / "workspace")
    assert w.create_file("sample.md", "नमस्ते").status == "succeeded"
    assert w.create_file("sample.md", "replace").error_code == "EXISTS"
    assert w.list_directory() == ["sample.md"]
    assert w.read_file("sample.md").data == "नमस्ते"
    second = w.ROOT / "linked.md"
    second.hardlink_to(w.ROOT / "sample.md")
    assert w.read_file(second.name).error_code == "DENIED"
