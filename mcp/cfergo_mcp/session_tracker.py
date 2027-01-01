# -*- coding: utf-8 -*-
"""HTTP 模式下的「活跃连接」追踪（进程内共享，不依赖 SDK 私有字段）。

背景
----
MCP SDK 的 ``StreamableHTTPSessionManager`` 内部虽然维护了活跃会话，但都是
私有字段、且不记录客户端来源（IP / User-Agent / 连接时间），也没有对外 API。
本模块用一层**自建的轻量 ASGI 中间件**在 HTTP 层记录这些信息，并暴露：

- :func:`snapshot`  —— 当前活跃连接的结构化快照（供 ``cn_help`` 的 sessions op）；
- :func:`mount`     —— 把 ``/__sessions`` 只读状态路由注册到 FastMCP 上（供 GUI 轮询）。

约定
----
- 仅 HTTP（streamable-http）模式有意义；stdio 模式没有「连接」概念，返回空列表；
- 来源信息在 ASGI ``scope`` 里捕获，属于**尽力而为**：本地回环显示 127.0.0.1，
  User-Agent 可能为空（取决于宿主 SDK 是否设置）；
- 记录只保留最近活跃时间，会话关闭（进程内无显式关闭回调时）按超时淘汰，
  避免无限增长。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

#: 会话无活动多久后视为过期（秒）。MCP SDK 默认不设 idle timeout，
#: 这里给一个保守的兜底，防止崩溃/断连的会话永久残留。
_IDLE_TTL = 300.0

#: 最多保留的会话记录数。
_MAX_SESSIONS = 256

#: 当前传输模式：只有 HTTP 模式调用过 :func:`mount` 后才是 streamable-http。
_transport = "stdio"


def current_transport() -> str:
    """返回当前传输模式（``stdio`` 或 ``streamable-http``）。"""
    return _transport


@dataclass
class _Session:
    session_id: str
    client: str
    user_agent: str
    created: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)


#: 进程内共享注册表：session_id -> _Session（线程安全）。
_lock = threading.Lock()
_sessions: dict[str, _Session] = {}

#: 被管理员标记「待断开」的会话：中间件见到这些 session_id 即拒绝后续请求并
#: 让其失效。断开是「软断开」——MCP 客户端下次请求会收到 410 并停止。
_disconnecting: set[str] = set()


def _now() -> float:
    return time.time()


def record(session_id: str | None, client: str, user_agent: str) -> None:
    """记录 / 更新一个会话的最近活跃时间。

    由 ASGI 中间件在每个 HTTP 请求上调用；``session_id`` 为 ``None`` 时
    （例如首次 initialize 尚未分配会话 ID）跳过，不影响统计。
    """
    if not session_id:
        return
    with _lock:
        existing = _sessions.get(session_id)
        if existing is None:
            if len(_sessions) >= _MAX_SESSIONS:
                _prune_locked()
            # If all records are still active, evict the least recently seen
            # one rather than allowing the registry to grow without bound.
            if len(_sessions) >= _MAX_SESSIONS:
                oldest_id = min(
                    _sessions,
                    key=lambda sid: _sessions[sid].last_seen,
                )
                _sessions.pop(oldest_id, None)
                _disconnecting.discard(oldest_id)
            _sessions[session_id] = _Session(
                session_id=session_id, client=client, user_agent=user_agent)
        else:
            existing.last_seen = _now()
            if client and existing.client == "unknown":
                existing.client = client
            if user_agent and not existing.user_agent:
                existing.user_agent = user_agent


def _prune_locked() -> None:
    """淘汰已过期的会话（调用方需已持有 ``_lock``）。"""
    cutoff = _now() - _IDLE_TTL
    # 使用 ``<=`` 而不是 ``<``：TTL 为 0 时应立即过期，且 Windows 上
    # time.time() 精度约 15ms，同一时钟刻度内 ``last_seen == cutoff``。
    for sid in [sid for sid, s in _sessions.items() if s.last_seen <= cutoff]:
        _sessions.pop(sid, None)
        _disconnecting.discard(sid)


def disconnect(session_id: str) -> bool:
    """标记一个会话待断开。返回是否确实存在该会话。

    真正生效在下一个 HTTP 请求：中间件发现被标记的 session_id 会返回 410
    Gone 并加 ``Connection: close``，客户端据此终止会话。stdio 模式无会话，
    返回 False。
    """
    with _lock:
        existed = session_id in _sessions
        if existed:
            _disconnecting.add(session_id)
        return existed


def is_disconnecting(session_id: str | None) -> bool:
    """查询会话是否被标记待断开（供中间件调用）。"""
    if not session_id:
        return False
    with _lock:
        return session_id in _disconnecting


def forget(session_id: str) -> None:
    """彻底移除一个会话记录（断开完成后清理）。"""
    with _lock:
        _sessions.pop(session_id, None)
        _disconnecting.discard(session_id)


def snapshot() -> dict[str, Any]:
    """返回当前活跃连接的结构化快照。

    返回::

        {"transport": "stdio" | "streamable-http", "count": N,
         "sessions": [{"session_id", "client", "user_agent",
                       "created", "last_seen", "idle_seconds"}]}
    """
    with _lock:
        _prune_locked()
        items = []
        for s in _sessions.values():
            items.append({
                "session_id": s.session_id,
                "client": s.client,
                "user_agent": s.user_agent,
                "created": round(s.created, 3),
                "last_seen": round(s.last_seen, 3),
                "idle_seconds": round(_now() - s.last_seen, 2),
                "disconnecting": s.session_id in _disconnecting,
            })
        items.sort(key=lambda x: x["last_seen"], reverse=True)
        return {
            "transport": _transport,
            "count": len(items),
            "sessions": items,
        }


# ---------------------------------------------------------------------------
# ASGI 中间件：在 HTTP 层捕获 client / UA / session-id
# ---------------------------------------------------------------------------
def _client_from_scope(scope: dict) -> str:
    client = scope.get("client") or scope.get("remote_addr")
    if isinstance(client, (tuple, list)) and client:
        host = client[0]
        port = client[1] if len(client) > 1 else None
        return f"{host}:{port}" if port else str(host)
    return str(client) if client else "unknown"


def _ua_from_scope(scope: dict) -> str:
    headers = scope.get("headers") or []
    for name, value in headers:
        if name.lower() == b"user-agent":
            try:
                return value.decode("utf-8", "replace")
            except Exception:  # pragma: no cover
                return ""
    return ""


def _session_id_from_scope(scope: dict) -> str | None:
    """从请求头里读取 ``mcp-session-id``（可能不存在）。"""
    headers = scope.get("headers") or []
    for name, value in headers:
        if name.lower() == b"mcp-session-id":
            try:
                return value.decode("ascii", "replace")
            except Exception:  # pragma: no cover
                return None
    return None


class SessionTrackingMiddleware:
    """轻量 ASGI 中间件：记录每个请求的来源与会话，其余原样透传。"""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        client = _client_from_scope(scope)
        user_agent = _ua_from_scope(scope)
        sid = _session_id_from_scope(scope)
        # 被管理员断开的会话：拒绝后续请求，让客户端停止。
        if is_disconnecting(sid):
            from starlette.responses import JSONResponse
            response = JSONResponse(
                {"error": "session_terminated",
                 "message": "该连接已被管理员断开"},
                status_code=410,
                headers={"Connection": "close"},
            )
            await response(scope, receive, send)
            forget(sid)  # type: ignore[arg-type]
            return
        record(sid, client, user_agent)
        # 把当前请求的会话信息绑定到 contextvar，供工具执行时写入调用轨迹。
        state = scope.get("state")
        auth_info = state.get("cfergo_auth") if isinstance(state, dict) else None
        from . import call_tracker
        ctx_token = call_tracker.bind_http_context(
            sid, client, user_agent, auth=auth_info if isinstance(auth_info, dict) else None)
        # 响应里也可能带 mcp-session-id（首次 initialize 时分配），包一层 send 捕获。
        async def _send(message) -> None:
            if message.get("type") == "http.response.start":
                for name, value in message.get("headers", []):
                    if name.lower() == b"mcp-session-id":
                        try:
                            record(value.decode("ascii", "replace"), client, user_agent)
                        except Exception:  # pragma: no cover
                            pass
                        break
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            call_tracker.reset_http_context(ctx_token)


def mount(app) -> None:
    """把 ``/__sessions`` 状态 / 断开路由注册到 FastMCP 实例上（供 GUI 使用）。

    依赖 ``fastmcp.custom_route``。路由本身不校验身份，但实际部署时会被
    :class:`~cfergo_mcp.auth.BearerAuthMiddleware` 统一保护（配置 token 后）。
    只在 HTTP 模式下由 ``cli.py`` 调用；stdio 模式无需也不会调用。
    """
    try:
        from starlette.responses import JSONResponse
    except ImportError:  # pragma: no cover - 无 starlette 时（理论上不会）降级
        return

    global _transport
    _transport = "streamable-http"

    @app.custom_route("/__sessions", methods=["GET"])
    async def _sessions_route(request):  # noqa: ANN001
        return JSONResponse(snapshot())

    @app.custom_route("/__sessions/{session_id}/disconnect", methods=["POST"])
    async def _disconnect_route(request):  # noqa: ANN001
        session_id = request.path_params.get("session_id", "")
        ok = disconnect(session_id)
        return JSONResponse(
            {"ok": ok, "session_id": session_id},
            status_code=200 if ok else 404,
        )
