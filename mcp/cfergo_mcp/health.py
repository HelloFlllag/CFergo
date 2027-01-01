# -*- coding: utf-8 -*-
"""MCP 服务健康信息：供 /__health 路由、cn_help(op="health") 与 GUI 探活共用。"""

from __future__ import annotations

import time
from typing import Any

_STARTED_AT = time.time()


def health_payload(*, transport: str = "stdio") -> dict[str, Any]:
    """返回服务健康快照（不依赖 FastMCP，可在任意进程内调用）。"""
    from . import __version__
    from .ops import GROUPS, IMPORT_ERRORS, total_ops

    try:
        from .auth import read_token_pool
        auth_required = bool(read_token_pool())
    except Exception:  # noqa: BLE001
        auth_required = False

    guest_info: dict[str, Any] = {}
    try:
        from . import guest as guest_mod
        policy = guest_mod.read_policy()
        guest_info = {
            "generation_enabled": bool(policy["enabled"]),
            "allowed_tools": list(policy["allowed_tools"]),
            "active_keys": guest_mod.active_key_count(),
            "max_active_keys": policy["max_active_keys"],
        }
    except Exception:  # noqa: BLE001 - 健康信息不能因临时密钥模块异常而失败
        guest_info = {}

    sessions = 0
    try:
        from .session_tracker import snapshot
        snap = snapshot()
        sessions = int(snap.get("count", 0) or 0)
        transport = str(snap.get("transport") or transport)
    except Exception:  # noqa: BLE001
        pass

    tool_count = len(GROUPS)
    op_count = total_ops()
    try:
        from .app import registered_state
        state = registered_state()
        if state["groups"]:
            tool_count = len(state["groups"])
            op_count = state["ops"]
    except Exception:  # noqa: BLE001  （stdio 或未 build 时回退到完整清单）
        pass

    return {
        "ok": True,
        "service": "CFergo-mcp",
        "version": __version__,
        "transport": transport,
        "tool_count": tool_count,
        "op_count": op_count,
        "auth_required": auth_required,
        "guest": guest_info,
        "sessions": sessions,
        "import_errors": dict(IMPORT_ERRORS),
        "uptime_seconds": round(max(0.0, time.time() - _STARTED_AT), 1),
    }


def mount(app) -> None:
    """把 ``/__health`` 路由注册到 FastMCP（HTTP 模式由鉴权中间件统一保护）。"""
    try:
        from starlette.responses import JSONResponse
    except ImportError:  # pragma: no cover - 无 starlette 时降级
        return

    @app.custom_route("/__health", methods=["GET"])
    async def _health_route(request):  # noqa: ANN001
        return JSONResponse(health_payload(transport="streamable-http"))
