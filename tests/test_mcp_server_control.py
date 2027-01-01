# -*- coding: utf-8 -*-
"""Regression tests for the MCP HTTP management helpers."""
from __future__ import annotations

import urllib.request

from lib import mcp_server_control as msc


class _Response:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self._payload


def test_disconnect_session_decodes_response_and_quotes_session_id(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return _Response(b'{"ok": true}')

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(msc, "auth_headers", lambda: {"Authorization": "Bearer t"})

    assert msc.disconnect_session("127.0.0.1", 8000, "a/b?c") is True
    assert captured["timeout"] == 1.0
    assert captured["request"].full_url == (
        "http://127.0.0.1:8000/__sessions/a%2Fb%3Fc/disconnect"
    )
    assert captured["request"].get_header("Authorization") == "Bearer t"


def test_disconnect_session_returns_false_for_invalid_response(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda request, timeout: _Response(b"not-json"))
    assert msc.disconnect_session("127.0.0.1", 8000, "sid") is False
