# -*- coding: utf-8 -*-
"""Session registry boundedness and cleanup tests."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parents[1]
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))
tracker = importlib.import_module("28zenro_mcp.session_tracker")


def _clear():
    with tracker._lock:
        tracker._sessions.clear()
        tracker._disconnecting.clear()


def setup_function(_function):
    _clear()


def teardown_function(_function):
    _clear()


def test_registry_evicts_oldest_when_full(monkeypatch):
    monkeypatch.setattr(tracker, "_MAX_SESSIONS", 2)
    tracker.record("one", "client", "ua")
    tracker.record("two", "client", "ua")
    tracker.record("three", "client", "ua")

    snapshot = tracker.snapshot()
    assert snapshot["count"] == 2
    assert {item["session_id"] for item in snapshot["sessions"]} == {"two", "three"}


def test_prune_clears_disconnect_marker(monkeypatch):
    monkeypatch.setattr(tracker, "_IDLE_TTL", 0)
    tracker.record("sid", "client", "ua")
    assert tracker.disconnect("sid") is True

    assert tracker.snapshot()["count"] == 0
    assert tracker.is_disconnecting("sid") is False
