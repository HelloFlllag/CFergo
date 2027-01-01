# -*- coding: utf-8 -*-
"""调用轨迹（call_tracker）测试：记录、过滤、有界、脱敏、上下文与工具入口集成。"""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parents[1]
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

call_tracker = importlib.import_module("cfergo_mcp.call_tracker")
contract = importlib.import_module("cfergo_mcp.contract")
bootstrap = importlib.import_module("cfergo_mcp.bootstrap")
ops = importlib.import_module("cfergo_mcp.ops")
app_mod = importlib.import_module("cfergo_mcp.app")

INDEX = {group.name: group for group in ops.GROUPS}
CTX = contract.Ctx(settings=bootstrap.Settings())


def _caller(session_id="sid-1", client_name="tester", **extra):
    data = {
        "transport": "streamable-http",
        "session_id": session_id,
        "client": "127.0.0.1:12345",
        "user_agent": "pytest-ua/1.0",
        "client_name": client_name,
        "client_version": "1.0",
    }
    data.update(extra)
    return data


def setup_function(_function):
    call_tracker.clear()


def teardown_function(_function):
    call_tracker.clear()


def test_record_and_snapshot_basic():
    saved = call_tracker.record(
        tool="cn_codec", op="base64_encrypt", ok=True,
        elapsed_ms=1.234, params={"data": "flag"}, caller=_caller(),
        request_id="req-1",
    )
    assert saved["seq"] == 1
    assert saved["tool"] == "cn_codec"
    assert saved["op"] == "base64_encrypt"
    assert saved["ok"] is True
    assert saved["error_code"] == ""
    assert saved["params"] == {"data": "flag"}
    assert saved["caller"]["session_id"] == "sid-1"
    assert saved["caller_id"] == "sid-1"
    assert saved["request_id"] == "req-1"
    assert "time" in saved

    snap = call_tracker.snapshot()
    assert snap["total"] == 1
    assert snap["returned"] == 1
    assert snap["latest_seq"] == 1
    assert snap["traces"][0]["seq"] == 1
    assert snap["callers"][0]["caller_id"] == "sid-1"


def test_filters_and_pagination():
    for index in range(5):
        call_tracker.record(
            tool="cn_codec" if index % 2 == 0 else "cn_crypto",
            op="base64_encrypt" if index % 2 == 0 else "rsa_recover_d",
            ok=index != 3,
            error_code="" if index != 3 else "lib_error",
            params={"data": f"d{index}"},
            caller=_caller(session_id="sid-a" if index < 3 else "sid-b"),
        )
    snap = call_tracker.snapshot(session_id="sid-a")
    assert snap["total"] == 3
    assert all(item["caller"]["session_id"] == "sid-a" for item in snap["traces"])

    snap = call_tracker.snapshot(tool="cn_codec", op="base64_encrypt")
    assert snap["total"] == 3
    assert all(item["tool"] == "cn_codec" for item in snap["traces"])

    snap = call_tracker.snapshot(ok=False)
    assert snap["total"] == 1
    assert snap["traces"][0]["error_code"] == "lib_error"

    snap = call_tracker.snapshot(since_seq=3)
    assert snap["total"] == 2
    assert [item["seq"] for item in snap["traces"]] == [4, 5]

    snap = call_tracker.snapshot(limit=2, offset=0)
    assert snap["returned"] == 2
    assert [item["seq"] for item in snap["traces"]] == [4, 5]
    assert snap["next_offset"] == 2

    snap = call_tracker.snapshot(limit=2, offset=2)
    assert [item["seq"] for item in snap["traces"]] == [2, 3]
    assert snap["next_offset"] == 4

    snap = call_tracker.snapshot(with_params=False)
    assert all("params" not in item for item in snap["traces"])


def test_bounded_registry(monkeypatch):
    monkeypatch.setattr(call_tracker, "MAX_TRACES", 2)
    for index in range(3):
        call_tracker.record(tool="cn_codec", op="op", ok=True,
                            params={"i": index}, caller=_caller())
    assert call_tracker.count() == 2
    snap = call_tracker.snapshot()
    assert [item["params"]["i"] for item in snap["traces"]] == [1, 2]


def test_params_masked_and_clipped():
    long_text = "x" * 1000
    call_tracker.record(
        tool="cn_codec", op="op", ok=True,
        params={"password": "hunter2", "token": "abc", "data": long_text},
        caller=_caller(),
    )
    snap = call_tracker.snapshot()
    params = snap["traces"][0]["params"]
    assert params["password"] == "***"
    assert params["token"] == "***"
    assert params["data"].startswith("x" * call_tracker.MAX_PARAM_CHARS)
    assert len(params["data"]) < len(long_text)


def test_callers_summary():
    call_tracker.record(tool="cn_codec", op="base64_encrypt", ok=True,
                        caller=_caller(session_id="sid-a"))
    call_tracker.record(tool="cn_codec", op="base64_decrypt", ok=False,
                        error_code="lib_error", caller=_caller(session_id="sid-a"))
    call_tracker.record(tool="cn_crypto", op="rsa_recover_d", ok=True,
                        caller=_caller(session_id="sid-b", client_name="other"))
    snap = call_tracker.snapshot()
    callers = {item["caller_id"]: item for item in snap["callers"]}
    assert set(callers) == {"sid-a", "sid-b"}
    a = callers["sid-a"]
    assert a["call_count"] == 2
    assert a["ok_count"] == 1
    assert a["error_count"] == 1
    assert a["tools"] == {"cn_codec": 2}
    assert a["ops"] == {"cn_codec/base64_encrypt": 1,
                        "cn_codec/base64_decrypt": 1}
    assert callers["sid-b"]["tools"] == {"cn_crypto": 1}


def test_http_context_binding():
    assert call_tracker.current_http_context() == {}
    token = call_tracker.bind_http_context("sid-x", "10.0.0.1:1", "ua")
    try:
        assert call_tracker.current_http_context()["session_id"] == "sid-x"
        assert call_tracker.current_http_context()["client"] == "10.0.0.1:1"
    finally:
        call_tracker.reset_http_context(token)
    assert call_tracker.current_http_context() == {}


def test_tool_entry_records_trace():
    group = INDEX["cn_codec"]
    tool = app_mod._make_tool(group)
    result = asyncio.run(tool("base64_encrypt", {"data": "flag"}, None))
    assert result["ok"] is True

    snap = call_tracker.snapshot()
    assert snap["total"] == 1
    trace = snap["traces"][0]
    assert trace["tool"] == "cn_codec"
    assert trace["op"] == "base64_encrypt"
    assert trace["ok"] is True
    assert trace["params"] == {"data": "flag"}
    assert trace["caller"]["transport"] == "stdio"
    assert trace["caller"]["session_id"] == "stdio"


def test_tool_entry_records_error_trace():
    group = INDEX["cn_codec"]
    tool = app_mod._make_tool(group)
    result = asyncio.run(tool("definitely_not_here", {}, None))
    assert result["ok"] is False

    snap = call_tracker.snapshot()
    assert snap["total"] == 1
    trace = snap["traces"][0]
    assert trace["ok"] is False
    assert trace["error_code"] == "invalid_op"
    assert trace["op"] == "definitely_not_here"


def test_traces_op_via_run_op():
    call_tracker.record(tool="cn_codec", op="base64_encrypt", ok=True,
                        params={"data": "flag"}, caller=_caller())
    payload = contract.run_op(INDEX["cn_help"], "traces", {"limit": 10}, CTX)
    assert payload["ok"] is True
    data = payload["data"]
    assert data["total"] == 1
    assert data["traces"][0]["tool"] == "cn_codec"
    assert data["callers"][0]["caller_id"] == "sid-1"


def test_collect_caller_prefers_request_headers():
    class _Headers:
        def __init__(self, data):
            self._data = {key.lower(): value for key, value in data.items()}

        def get(self, key, default=None):
            return self._data.get(str(key).lower(), default)

    class _Client:
        host = "10.0.0.9"
        port = 4321

    class _Request:
        headers = _Headers({"mcp-session-id": "sid-req",
                            "user-agent": "req-ua/2"})
        client = _Client()

    class _Ctx:
        request_id = "42"

        class request_context:
            request = _Request()

        class session:
            class client_params:
                class clientInfo:
                    name = "req-client"
                    version = "2.0"

    caller = app_mod._collect_caller(_Ctx())
    assert caller["session_id"] == "sid-req"
    assert caller["client"] == "10.0.0.9:4321"
    assert caller["user_agent"] == "req-ua/2"
    assert caller["client_name"] == "req-client"
    assert caller["client_version"] == "2.0"
    assert caller["request_id"] == "42"
