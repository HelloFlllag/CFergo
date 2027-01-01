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


def test_is_loopback_host():
    assert msc.is_loopback_host("127.0.0.1") is True
    assert msc.is_loopback_host("127.0.0.2") is True
    assert msc.is_loopback_host("localhost") is True
    assert msc.is_loopback_host("::1") is True
    assert msc.is_loopback_host("0.0.0.0") is False
    assert msc.is_loopback_host("192.168.1.2") is False
    assert msc.is_loopback_host("") is False


def test_preflight_rejects_non_loopback_without_tokens(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: False)
    err = msc.preflight("0.0.0.0", 8000, tokens=[])
    assert err and "Bearer Token" in err


def test_preflight_allows_non_loopback_with_tokens(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: False)
    assert msc.preflight("0.0.0.0", 8000, tokens=["secret"]) is None


def test_preflight_rejects_port_in_use(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: True)
    err = msc.preflight("127.0.0.1", 8000, tokens=[])
    assert err and "已被占用" in err


def test_preflight_validates_port(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: False)
    assert "1-65535" in (msc.preflight("127.0.0.1", 0, tokens=[]) or "")
    assert "端口无效" in (msc.preflight("127.0.0.1", "abc", tokens=[]) or "")


def test_probe_status_recognizes_cfergo_service(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: True)
    monkeypatch.setattr(msc, "health", lambda *a, **k: {
        "service": "CFergo-mcp", "version": "1.0.1", "tool_count": 17,
    })
    info = msc.probe_status("127.0.0.1", 8000)
    assert info["listening"] is True
    assert info["service_ok"] is True
    assert info["health"]["version"] == "1.0.1"


def test_probe_status_detects_foreign_service(monkeypatch):
    monkeypatch.setattr(msc, "port_open", lambda *a, **k: True)
    monkeypatch.setattr(msc, "health", lambda *a, **k: None)
    info = msc.probe_status("127.0.0.1", 8000)
    assert info["listening"] is True
    assert info["service_ok"] is False


def test_health_uses_auth_header(monkeypatch):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return _Response(b'{"service": "CFergo-mcp", "ok": true}')

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(msc, "auth_headers", lambda: {"Authorization": "Bearer t"})
    info = msc.health("127.0.0.1", 8000)
    assert info["service"] == "CFergo-mcp"
    assert captured["request"].full_url == "http://127.0.0.1:8000/__health"
    assert captured["request"].get_header("Authorization") == "Bearer t"


def test_default_host_config_text_contains_cfergo():
    text = msc.default_host_config_text()
    assert '"CFergo"' in text
    assert "command" in text and "args" in text
