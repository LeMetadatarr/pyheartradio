"""Session selection with and without the optional ``unblock_requests`` package."""
import sys
import types

import pytest
import requests

from pyheartradio import IHeartRadio


class FakeCloudflare(requests.Session):
    def __init__(self, **kwargs):
        super().__init__()
        self.kwargs = kwargs


def _install(monkeypatch, cls):
    module = types.ModuleType("unblock_requests")
    module.CloudflareSession = cls
    monkeypatch.setitem(sys.modules, "unblock_requests", module)


def _remove(monkeypatch):
    monkeypatch.setitem(sys.modules, "unblock_requests", None)


def test_extra_present_selects_cloudflare_session(monkeypatch):
    _install(monkeypatch, FakeCloudflare)
    session = IHeartRadio().session
    assert type(session) is FakeCloudflare
    assert session.kwargs == {"env_prefix": "PYHEARTRADIO", "wayback_fallback": True}

def test_extra_absent_selects_fallback(monkeypatch):
    _remove(monkeypatch)
    session = IHeartRadio().session
    assert type(session) is requests.Session

def test_construction_error_is_not_hidden(monkeypatch):
    def broken(**kwargs):
        raise ValueError("bad configuration")

    _install(monkeypatch, broken)
    with pytest.raises(ValueError, match="bad configuration"):
        IHeartRadio().session
