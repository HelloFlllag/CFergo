# -*- coding: utf-8 -*-
"""调用轨迹（call trace）追踪：记录「谁调用了什么、结果如何」。

背景
----
MCP 服务此前只追踪了 HTTP 连接（见 :mod:`session_tracker`），但看不到每个
调用者具体调用过哪些工具 / op、参数、成败与耗时。本模块在进程内维护一个有界
的调用记录，供：

- ``cn_help(op="traces")``（stdio / HTTP 均可）查询；
- HTTP 模式下的 ``GET /__traces`` 只读端点（供 GUI / 管理端轮询）；
- 按调用者（session_id / 客户端名）汇总调用统计。

约定
----
- 只保留最近 :data:`MAX_TRACES` 条，超出淘汰最旧的，避免无限增长；
- 参数在记录前经过 :func:`envelope.mask_params` 脱敏，并做长度裁剪；
- HTTP 模式下由 :class:`session_tracker.SessionTrackingMiddleware` 把当前请求
  的 session_id / 来源 / UA 绑定到 :func:`bind_http_context`，工具执行时读取；
- stdio 模式没有 HTTP 会话，session_id 记为 ``"stdio"``，调用者身份靠 MCP
  ``initialize`` 的 ``clientInfo`` 识别。
"""

from __future__ import annotations

import contextvars
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .envelope import mask_params, to_jsonable

#: 最多保留的调用记录条数（有界，防无限增长）。
MAX_TRACES = 2000

#: 单条参数值裁剪长度（字符），避免超大 payload 撑爆内存 / 上下文。
MAX_PARAM_CHARS = 400

#: 单条记录里最多保留的参数键数量。
MAX_PARAM_KEYS = 50

#: 当前请求的 HTTP 上下文：由 ASGI 中间件在请求进入时绑定。
_http_ctx: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "cfergo_mcp_http_ctx", default=None)


def bind_http_context(session_id: str | None, client: str, user_agent: str,
                      auth: dict[str, Any] | None = None):
    """绑定当前 HTTP 请求的会话 / 鉴权信息，返回 contextvar token（供 reset）。"""
    info = auth if isinstance(auth, dict) else {}
    return _http_ctx.set({
        "session_id": session_id or "",
        "client": client or "",
        "user_agent": user_agent or "",
        "key_type": str(info.get("type") or ""),
        "key_id": str(info.get("key_id") or ""),
        "key_name": str(info.get("name") or ""),
    })


def reset_http_context(token) -> None:
    """恢复 HTTP 上下文绑定。"""
    try:
        _http_ctx.reset(token)
    except ValueError:  # pragma: no cover - token 与当前上下文不匹配时忽略
        pass


def current_http_context() -> dict[str, str]:
    """读取当前请求的 HTTP 上下文（无则返回空 dict）。"""
    return dict(_http_ctx.get() or {})


def _clip(value: Any, max_len: int = MAX_PARAM_CHARS) -> Any:
    """对参数值做长度裁剪（保留可读前缀与原始长度提示）。"""
    if isinstance(value, str):
        if len(value) <= max_len:
            return value
        return value[:max_len] + f"…（共 {len(value)} 字符）"
    if isinstance(value, dict):
        items = list(value.items())
        clipped: dict[str, Any] = {}
        for key, item in items[:MAX_PARAM_KEYS]:
            clipped[str(key)] = _clip(item, max_len)
        if len(items) > MAX_PARAM_KEYS:
            clipped["…"] = f"其余 {len(items) - MAX_PARAM_KEYS} 项已省略"
        return clipped
    if isinstance(value, (list, tuple)):
        items = list(value)
        clipped_items = [_clip(item, max_len) for item in items[:MAX_PARAM_KEYS]]
        if len(items) > MAX_PARAM_KEYS:
            clipped_items.append(f"…（其余 {len(items) - MAX_PARAM_KEYS} 项已省略）")
        return clipped_items
    return value


def _safe_params(params: Any) -> dict[str, Any]:
    """脱敏 + 裁剪参数；异常时降级为空 dict（追踪失败不能影响工具）。"""
    if not isinstance(params, dict):
        return {}
    try:
        masked = mask_params(params)
        return _clip(masked)
    except Exception:  # pragma: no cover - 极端对象序列化失败时降级
        return {}


def _caller_id(caller: dict[str, str]) -> str:
    key_id = str(caller.get("key_id") or "").strip()
    if key_id and str(caller.get("key_type") or "") == "guest":
        return f"key:{key_id}"
    if key_id and str(caller.get("key_type") or "") == "admin":
        return "admin"
    session_id = str(caller.get("session_id") or "").strip()
    if session_id:
        return session_id
    client_name = str(caller.get("client_name") or "").strip()
    if client_name:
        return f"client:{client_name}"
    return "anonymous"


def _fmt_time(ts: float) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    except (OSError, ValueError):  # pragma: no cover
        return ""


@dataclass
class _Trace:
    seq: int
    ts: float
    tool: str
    op: str
    ok: bool
    error_code: str
    elapsed_ms: float
    params: dict[str, Any]
    caller: dict[str, str]
    request_id: str

    def to_dict(self, *, with_params: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "seq": self.seq,
            "ts": round(self.ts, 3),
            "time": _fmt_time(self.ts),
            "tool": self.tool,
            "op": self.op,
            "ok": self.ok,
            "error_code": self.error_code,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "caller": dict(self.caller),
            "caller_id": _caller_id(self.caller),
            "request_id": self.request_id,
        }
        if with_params:
            payload["params"] = dict(self.params)
        return payload


#: 进程内共享轨迹存储（线程安全）。
_lock = threading.Lock()
_traces: list[_Trace] = []
_next_seq = 0


def record(*, tool: str, op: str, ok: bool, error_code: str = "",
           elapsed_ms: float = 0.0, params: Any = None,
           caller: dict[str, str] | None = None,
           request_id: str = "") -> dict[str, Any]:
    """追加一条调用轨迹（有界），返回该条记录的可序列化副本。

    该函数不应抛异常影响工具执行；调用方也可再包一层 try/except。
    """
    global _next_seq
    caller_info: dict[str, str] = {
        "transport": str((caller or {}).get("transport") or "stdio"),
        "session_id": str((caller or {}).get("session_id") or ""),
        "client": str((caller or {}).get("client") or ""),
        "user_agent": str((caller or {}).get("user_agent") or ""),
        "client_name": str((caller or {}).get("client_name") or ""),
        "client_version": str((caller or {}).get("client_version") or ""),
        "key_type": str((caller or {}).get("key_type") or ""),
        "key_id": str((caller or {}).get("key_id") or ""),
        "key_name": str((caller or {}).get("key_name") or ""),
    }
    safe_params = _safe_params(params)
    with _lock:
        _next_seq += 1
        trace = _Trace(
            seq=_next_seq,
            ts=time.time(),
            tool=str(tool or ""),
            op=str(op or ""),
            ok=bool(ok),
            error_code=str(error_code or ""),
            elapsed_ms=float(elapsed_ms or 0.0),
            params=safe_params,
            caller=caller_info,
            request_id=str(request_id or ""),
        )
        _traces.append(trace)
        overflow = len(_traces) - MAX_TRACES
        if overflow > 0:
            del _traces[:overflow]
    return trace.to_dict()


def _summarize_callers(traces: list[_Trace]) -> list[dict[str, Any]]:
    """按调用者聚合：调用次数、成败、工具分布、首次/最近调用时间。"""
    groups: dict[str, dict[str, Any]] = {}
    for trace in traces:
        cid = _caller_id(trace.caller)
        entry = groups.get(cid)
        if entry is None:
            entry = {
                "caller_id": cid,
                "session_id": trace.caller.get("session_id", ""),
                "transport": trace.caller.get("transport", ""),
                "client": trace.caller.get("client", ""),
                "user_agent": trace.caller.get("user_agent", ""),
                "client_name": trace.caller.get("client_name", ""),
                "client_version": trace.caller.get("client_version", ""),
                "key_type": trace.caller.get("key_type", ""),
                "key_id": trace.caller.get("key_id", ""),
                "key_name": trace.caller.get("key_name", ""),
                "call_count": 0,
                "ok_count": 0,
                "error_count": 0,
                "first_seen": trace.ts,
                "last_seen": trace.ts,
                "tools": {},
                "ops": {},
            }
            groups[cid] = entry
        entry["call_count"] += 1
        if trace.ok:
            entry["ok_count"] += 1
        else:
            entry["error_count"] += 1
        entry["first_seen"] = min(entry["first_seen"], trace.ts)
        entry["last_seen"] = max(entry["last_seen"], trace.ts)
        entry["tools"][trace.tool] = entry["tools"].get(trace.tool, 0) + 1
        op_key = f"{trace.tool}/{trace.op}"
        entry["ops"][op_key] = entry["ops"].get(op_key, 0) + 1
    out = list(groups.values())
    out.sort(key=lambda item: item["last_seen"], reverse=True)
    for item in out:
        item["first_seen"] = round(item["first_seen"], 3)
        item["last_seen"] = round(item["last_seen"], 3)
        item["first_time"] = _fmt_time(item["first_seen"])
        item["last_time"] = _fmt_time(item["last_seen"])
    return out


def _match(trace: _Trace, *, session_id: str, tool: str, op: str,
           ok: bool | None, since_seq: int) -> bool:
    if since_seq and trace.seq <= since_seq:
        return False
    if session_id and trace.caller.get("session_id", "") != session_id:
        return False
    if tool and trace.tool != tool:
        return False
    if op and trace.op != op:
        return False
    if ok is not None and trace.ok is not ok:
        return False
    return True


def snapshot(*, limit: int = 50, session_id: str = "", tool: str = "",
             op: str = "", ok: bool | None = None, since_seq: int = 0,
             offset: int = 0, with_params: bool = True) -> dict[str, Any]:
    """返回调用轨迹快照（支持过滤、分页与增量拉取）。

    返回的 ``traces`` 按发生时间正序（``seq`` 升序）排列，且只包含当前页
    （最近 ``limit`` 条、跳过 ``offset`` 条）；``callers`` 为过滤后全部匹配记录
    的调用者汇总（不受分页影响）。
    """
    limit = max(1, min(int(limit or 50), 500))
    offset = max(0, int(offset or 0))
    since_seq = max(0, int(since_seq or 0))
    with _lock:
        all_traces = list(_traces)
        latest_seq = _next_seq
    matched = [
        trace for trace in all_traces
        if _match(trace, session_id=session_id, tool=tool, op=op,
                  ok=ok, since_seq=since_seq)
    ]
    total = len(matched)
    ordered = sorted(matched, key=lambda trace: trace.seq, reverse=True)
    page = ordered[offset:offset + limit]
    page.sort(key=lambda trace: trace.seq)
    next_offset = offset + limit if offset + limit < total else None
    return {
        "transport": _transport_name(),
        "total": total,
        "returned": len(page),
        "offset": offset,
        "limit": limit,
        "latest_seq": latest_seq,
        "next_offset": next_offset,
        "traces": [trace.to_dict(with_params=with_params) for trace in page],
        "callers": _summarize_callers(matched),
    }


def count() -> int:
    """当前保留的轨迹条数。"""
    with _lock:
        return len(_traces)


def clear() -> int:
    """清空全部轨迹，返回清掉的条数（测试 / 管理用）。"""
    global _next_seq
    with _lock:
        removed = len(_traces)
        _traces.clear()
        _next_seq = 0
    return removed


def _transport_name() -> str:
    try:
        from .session_tracker import current_transport
        return current_transport()
    except Exception:  # pragma: no cover
        return "stdio"


# ---------------------------------------------------------------------------
# HTTP 只读端点：/__traces
# ---------------------------------------------------------------------------
def _parse_bool(text: Any) -> bool | None:
    if isinstance(text, bool):
        return text
    if text is None:
        return None
    value = str(text).strip().lower()
    if value in ("1", "true", "yes", "y", "on"):
        return True
    if value in ("0", "false", "no", "n", "off"):
        return False
    return None


def _parse_int(text: Any, default: int) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return default


def mount(app) -> None:
    """把 ``/__traces`` 只读端点注册到 FastMCP（HTTP 模式，受 Bearer 鉴权保护）。"""
    try:
        from starlette.responses import JSONResponse
    except ImportError:  # pragma: no cover - 无 starlette 时降级
        return

    @app.custom_route("/__traces", methods=["GET"])
    async def _traces_route(request):  # noqa: ANN001
        q = request.query_params
        payload = snapshot(
            limit=_parse_int(q.get("limit"), 50),
            session_id=str(q.get("session_id") or ""),
            tool=str(q.get("tool") or ""),
            op=str(q.get("op") or ""),
            ok=_parse_bool(q.get("ok")),
            since_seq=_parse_int(q.get("since_seq"), 0),
            offset=_parse_int(q.get("offset"), 0),
            with_params=str(q.get("with_params", "true")).strip().lower()
            not in ("0", "false", "no", "off"),
        )
        return JSONResponse(payload)
