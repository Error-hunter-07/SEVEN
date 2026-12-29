"""Approval responses must be scoped, fresh and revocable."""
from dataclasses import replace
import time
from Runtime.approval_channel import Commands
from ToolCalling.approval import Grants
from ToolCalling.permissions import Approval


def test_scopes_and_expiry(tmp_path):
    path = tmp_path / "grants"
    store = Grants(path)
    req = Approval("n", "t", "set_volume", "audio.control", "20", time.monotonic()+10)
    assert store.decide(req, lambda *_: "always")
    deny = lambda *_: "deny"
    assert Grants(path).decide(req, deny)
    assert not store.decide(replace(req, target="50"), deny)
    store.reset()
    assert not store.decide(req, deny)
    assert not store.decide(replace(req, expires=0), lambda *_: "once")
    assert not store.decide(replace(req, capability="clipboard.read"), lambda *_: "always")


def test_pending_queue_and_stale_nonce():
    req = Approval("n", "t", "sample", "clipboard.read", "{}", time.monotonic()+10)
    lines = ['{"kind":"activity"}','{"kind":"approval","id":"old","decision":"once"}',
             '{"kind":"approval","id":"n","decision":"deny"}']
    channel = Commands(lines, lambda **kwargs: None)
    assert channel.prompt(req, False) == "deny"
    assert list(channel) == lines[:1]
