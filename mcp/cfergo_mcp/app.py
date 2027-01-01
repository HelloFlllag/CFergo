# -*- coding: utf-8 -*-
"""FastMCP 组装：工具注册 + 资源。

每个工具组的签名完全一致，这是本服务的核心约定::

    cn_<group>(op: str, params: dict | None = None) -> dict   # 统一返回信封

这样宿主只需要理解一种调用形态；具体能力用 ``cn_help`` 发现。
"""

from __future__ import annotations

import json
import threading
from typing import Any

import anyio
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations

from . import __version__
from .bootstrap import log, settings
from .contract import Ctx, Group, run_op
from .envelope import mask_params
from .ops import GROUPS


def group_annotations(group: Group) -> ToolAnnotations:
    """按工具组风险等级生成 MCP 工具注解，便于 Agent 判断安全性。"""
    risks = set(group.risks())
    read_only = risks <= {"safe", "read"}
    return ToolAnnotations(
        readOnlyHint=read_only,
        destructiveHint=bool(risks & {"write", "intrusive"}),
        idempotentHint=read_only,
        openWorldHint=bool(risks & {"network", "intrusive"}),
    )


def _instructions() -> str:
    """从真实注册表生成工具组清单，避免文档与实际工具集漂移。"""
    groups = "\n".join(f"- {g.name:<16}{g.summary}" for g in GROUPS)
    return (
        "CFergo 密码学 / 安全工具集（Python，本地执行）。\n\n"
        "调用形态（所有工具一致）：\n"
        "    cn_<group>(op=\"<操作名>\", params={...})\n\n"
        "推荐流程：\n"
        "1. cn_help(op=\"list\")                      → 全部工具与 op 名单\n"
        "2. cn_help(op=\"help\", params={\"op\": \"…\"})  → 该 op 的参数表 / 返回 / 示例\n"
        "3. 调用目标工具\n"
        "4. 结果统一是 {\"ok\": bool, \"tool\", \"op\", \"data\"|\"error\", \"meta\"}\n\n"
        f"工具组（共 {len(GROUPS)} 个）：\n{groups}\n\n"
        "注意：\n"
        "- 主动探测与爆破类 op 仅可用于已授权目标；\n"
        "- 长任务都有参数上限（如 max_seconds / max_links / limit），先小范围试探；\n"
        "- 进度日志写 stderr，宿主提供 progressToken 时也会发 notifications/progress。\n"
        "- 工具注解 readOnlyHint / destructiveHint / idempotentHint / openWorldHint\n"
        "  由该组 op 的风险等级推导；不确定时先调 cn_help(op=\"help\")；\n"
        "- 错误信封的 error.code 与 error.retryable 可用于决定是否重试；\n"
        "- HTTP 模式可调用 cn_help(op=\"health\") 查看版本、工具数与连接数。\n"
    )


INSTRUCTIONS = _instructions()

#: 最近一次 build_app 实际注册的工具组 / op 数量（供健康检查准确展示）。
_REGISTERED_STATE: dict[str, Any] = {"groups": [], "ops": 0}


def registered_state() -> dict[str, Any]:
    """返回实际注册到 FastMCP 的工具组名单与 op 总数（副本）。"""
    return {"groups": list(_REGISTERED_STATE["groups"]), "ops": int(_REGISTERED_STATE["ops"])}


def _collect_caller(mcp_ctx: Context | None) -> dict[str, str]:
    """收集当前调用的调用者身份（HTTP 会话 / 来源 / 客户端信息）。

    任何字段获取失败都降级为空字符串——轨迹采集不能影响工具本身。
    """
    from . import call_tracker, session_tracker
    http_ctx = call_tracker.current_http_context()
    transport = session_tracker.current_transport()
    client_name = ""
    client_version = ""
    request_id = ""
    if mcp_ctx is not None:
        try:
            request_id = str(mcp_ctx.request_id)
        except Exception:  # noqa: BLE001
            pass
        try:
            cp = getattr(mcp_ctx.session, "client_params", None)
            info = getattr(cp, "clientInfo", None) if cp is not None else None
            if info is not None:
                client_name = str(getattr(info, "name", "") or "")
                client_version = str(getattr(info, "version", "") or "")
        except Exception:  # noqa: BLE001
            pass
        # streamable-http 下 RequestContext.request 就是本次请求的 Starlette
        # Request：从中读取 mcp-session-id 与来源，比 contextvar 更可靠
        # （工具运行在会话任务里，contextvar 可能停留在 initialize 时的值）。
        try:
            request = getattr(mcp_ctx.request_context, "request", None)
            if request is not None:
                headers = getattr(request, "headers", None)
                if headers is not None:
                    sid = headers.get("mcp-session-id") or ""
                    if sid:
                        http_ctx["session_id"] = str(sid)
                    ua = headers.get("user-agent") or ""
                    if ua:
                        http_ctx["user_agent"] = str(ua)
                client = getattr(request, "client", None)
                if client is not None:
                    host = getattr(client, "host", None)
                    port = getattr(client, "port", None)
                    if host:
                        http_ctx["client"] = f"{host}:{port}" if port else str(host)
        except Exception:  # noqa: BLE001
            pass
    session_id = http_ctx.get("session_id") or ("stdio" if transport == "stdio" else "")
    return {
        "transport": transport,
        "session_id": session_id,
        "client": http_ctx.get("client", ""),
        "user_agent": http_ctx.get("user_agent", ""),
        "client_name": client_name,
        "client_version": client_version,
        "request_id": request_id,
        "key_type": http_ctx.get("key_type", ""),
        "key_id": http_ctx.get("key_id", ""),
        "key_name": http_ctx.get("key_name", ""),
    }


def _local_identity() -> dict[str, Any]:
    return {"type": "local", "key_id": "", "name": "local",
            "allowed_tools": ["*"], "max_calls": 0, "used_calls": 0,
            "remaining_calls": None}


def _request_from_ctx(mcp_ctx: Context | None):
    try:
        return getattr(mcp_ctx.request_context, "request", None)
    except Exception:  # noqa: BLE001 - stdio 或取不到请求上下文
        return None


def _resolve_call_identity(mcp_ctx: Context | None, tool: str,
                           op: str) -> dict[str, Any]:
    """解析本次工具调用的身份（管理员 / 游客临时密钥 / 本地开放）。

    游客临时密钥在工具分发层做最终鉴权并原子扣减一次调用配额；
    管理密钥不扣次数；stdio 模式为本地全量权限。
    """
    from . import guest, session_tracker
    from .auth import bearer_from_headers
    try:
        transport = session_tracker.current_transport()
    except Exception:  # noqa: BLE001
        transport = "stdio"
    request = _request_from_ctx(mcp_ctx)
    if transport != "streamable-http" and request is None:
        return {"ok": True, "identity": _local_identity()}
    token = ""
    if request is not None:
        token = bearer_from_headers(getattr(request, "headers", None)) or ""
    if not token:
        # 管理员密钥池为空时与旧版一致：不鉴权放行
        if not guest.read_admin_tokens():
            identity = _local_identity()
            identity["type"] = "open"
            identity["name"] = ""
            return {"ok": True, "identity": identity}
        return {"ok": False, "code": "unauthorized",
                "message": "缺少 Authorization: Bearer <密钥>（管理员密钥或有效的临时密钥）",
                "http_status": 401}
    return guest.authorize_call(token, tool, op)


def _identity_fields(identity: dict[str, Any] | None) -> dict[str, str]:
    info = identity if isinstance(identity, dict) else {}
    return {
        "key_type": str(info.get("type") or ""),
        "key_id": str(info.get("key_id") or ""),
        "key_name": str(info.get("name") or ""),
    }


def _auth_denied_envelope(tool: str, op: str, result: dict[str, Any],
                          params: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "tool": tool,
        "op": op or "?",
        "error": {
            "code": str(result.get("code") or "unauthorized"),
            "message": str(result.get("message") or "鉴权失败"),
            "retryable": False,
        },
        "meta": {
            "module": "cfergo_mcp.auth",
            "risk": "safe",
            "elapsed_ms": 0.0,
            "params": mask_params(params if isinstance(params, dict) else {}),
        },
    }


def _record_trace(group: Group, op: str, envelope: dict[str, Any] | None,
                  caller: dict[str, str], raw_params: Any = None,
                  error_code: str = "") -> None:
    """把一次工具调用写入调用轨迹（失败静默，不影响返回）。"""
    try:
        from . import call_tracker
        tool = group.name
        op_name = op
        ok = False
        code = error_code
        elapsed = 0.0
        params: Any = raw_params if raw_params is not None else {}
        if isinstance(envelope, dict):
            tool = str(envelope.get("tool") or tool)
            op_name = str(envelope.get("op") or op_name)
            ok = bool(envelope.get("ok"))
            meta = envelope.get("meta") or {}
            elapsed = float(meta.get("elapsed_ms") or 0.0)
            meta_params = meta.get("params")
            if isinstance(meta_params, dict) and meta_params:
                params = meta_params
            if not ok:
                err = envelope.get("error") or {}
                code = str(err.get("code") or code)
        call_tracker.record(
            tool=tool, op=op_name, ok=ok, error_code=code,
            elapsed_ms=elapsed, params=params, caller=caller,
            request_id=caller.get("request_id", ""),
        )
    except Exception:  # noqa: BLE001 - 轨迹失败不能影响工具返回
        pass


def _make_tool(group: Group):
    """生成一个工具函数：签名固定为 (op, params, ctx)，返回统一信封。

    ``ctx`` 由 MCP SDK 注入。工具体放到工作线程执行，事件循环保持可响应：
    客户端发来 ``notifications/cancelled`` 时置位 ``Ctx.stop``，让支持 stop
    的 lib 函数尽快退出；进度回调则转发为协议级 progress 通知。
    """

    async def tool(op: str, params: dict[str, Any] | None = None,
                   mcp_ctx: Context | None = None) -> dict[str, Any]:
        try:
            caller = _collect_caller(mcp_ctx)
        except Exception:  # noqa: BLE001 - 轨迹采集失败不能影响工具
            caller = {}
        auth_result = _resolve_call_identity(mcp_ctx, group.name, str(op or ""))
        if not auth_result.get("ok"):
            denied = _auth_denied_envelope(group.name, str(op or ""),
                                           auth_result, params)
            _record_trace(group, str(op or ""), denied, caller, raw_params=params,
                          error_code=str(auth_result.get("code") or "unauthorized"))
            return denied
        identity = auth_result.get("identity") or _local_identity()
        if isinstance(identity, dict):
            caller.update(_identity_fields(identity))
        stop = threading.Event()
        progress_cb = None
        if mcp_ctx is not None:
            async def _report(*args: Any) -> None:
                numbers = [a for a in args
                           if isinstance(a, (int, float)) and not isinstance(a, bool)]
                message = " ".join(
                    str(a) for a in args
                    if not isinstance(a, (int, float)) or isinstance(a, bool))
                await mcp_ctx.report_progress(
                    numbers[0] if numbers else 0,
                    numbers[1] if len(numbers) > 1 else None,
                    message or None,
                )

            def progress_cb(*args: Any) -> None:  # type: ignore[no-redef]
                try:
                    anyio.from_thread.run(_report, *args)
                except BaseException:  # noqa: BLE001 - 进度失败不能影响工具
                    pass

        ctx = Ctx(settings=settings(), prefix=f"{group.name}/{op} ",
                  stop=stop, progress_cb=progress_cb, identity=identity)

        def _run() -> dict[str, Any]:
            return run_op(group, op, params, ctx)

        try:
            # cancellable=True：取消时立刻把 CancelledError 抛给本协程（从而
            # 置位 stop），工作线程自然收尾；否则 anyio 默认会等线程跑完。
            result = await anyio.to_thread.run_sync(_run, cancellable=True)
        except BaseException as exc:
            # anyio 取消的是等待中的协程，工作线程不会自动停下；把 stop
            # 传进去，让检查 stop 的扫描 / 爆破循环自行收尾。
            stop.set()
            _record_trace(group, str(op or ""), None, caller,
                          raw_params=params,
                          error_code="cancelled"
                          if type(exc).__name__ in ("CancelledError", "Cancelled")
                          else "internal")
            raise
        _record_trace(group, str(op or ""), result, caller, raw_params=params)
        return result

    tool.__name__ = group.name
    tool.__qualname__ = group.name
    tool.__doc__ = group.tool_description()
    return tool


def build_app(host: str = "127.0.0.1", port: int = 8000,
              debug: bool = False, track_sessions: bool = False) -> FastMCP:
    """构建 FastMCP 应用（工具 + 资源）。

    工具注册支持按组禁用：配置键 ``mcp_server.disabled_groups``（与 GUI /
    CLI 共享的 config.json）里列出的 ``cn_*`` 组不注册。``cn_help`` 是
    宿主的发现 / 契约入口**永远注册**——名单里即使写了它也会被忽略，
    否则其余工具组对 Agent 完全不可见。

    ``track_sessions=True``（HTTP 模式）时，额外挂一层轻量 ASGI 中间件记录
    活跃连接的来源（IP / UA / session_id），并注册 ``/__sessions`` 只读状态
    路由供 GUI 轮询；同时给 ``cn_help`` 加 ``sessions`` op。stdio 模式不启用。
    """
    app = FastMCP(
        "CFergo",
        instructions=INSTRUCTIONS,
        host=host,
        port=port,
        debug=debug,
        log_level="ERROR" if not debug else "DEBUG",
    )
    from .bootstrap import ALWAYS_ON_GROUPS
    raw_disabled = settings().section("mcp_server").get("disabled_groups") or []
    # Be defensive with hand-edited config files: a single string should mean
    # one group, not an iterable of individual characters.
    if isinstance(raw_disabled, str):
        raw_disabled = [raw_disabled]
    elif not isinstance(raw_disabled, (list, tuple, set)):
        raw_disabled = []
    disabled = {name for name in raw_disabled if isinstance(name, str)}
    skipped: list[str] = []
    registered_ops = 0
    registered_groups: list[str] = []
    for group in GROUPS:
        if group.name in disabled and group.name not in ALWAYS_ON_GROUPS:
            skipped.append(group.name)
            log(f"跳过工具组 {group.name}（已在配置中禁用）")
            continue
        app.add_tool(
            _make_tool(group),
            name=group.name,
            title=group.title,
            description=group.tool_description(),
            annotations=group_annotations(group),
            meta={"group": group.name, "risks": group.risks(),
                  "op_count": len(group.ops)},
            structured_output=False,
        )
        registered_ops += len(group.ops)
        registered_groups.append(group.name)
    _REGISTERED_STATE["groups"] = registered_groups
    _REGISTERED_STATE["ops"] = registered_ops
    _register_resources(app)
    if track_sessions:
        from .auth import BearerAuthMiddleware
        from . import guest as guest_module
        from .health import mount as mount_health
        from .session_tracker import SessionTrackingMiddleware, mount
        mount(app)  # 注册 /__sessions 只读状态路由
        mount_health(app)  # 注册 /__health 健康检查路由
        guest_module.mount(app)  # 注册 /__guest/* 与 /__admin/guest/* 路由
        from . import call_tracker
        call_tracker.mount(app)  # 注册 /__traces 调用轨迹只读端点
        # 包裹 streamable_http_app：让 FastMCP 构造出的 Starlette app 在
        # 返回前依次套上「鉴权 → 连接追踪」两层中间件。
        _original = app.streamable_http_app

        def _wrapped_streamable_http_app():
            inner = _original()
            auth = BearerAuthMiddleware(inner)
            if auth.enabled:
                log(f"HTTP 鉴权已启用（管理员密钥 {auth.count} 把 + 临时密钥，"
                    "命中管理员密钥或有效临时密钥才放行）")
            else:
                log("[warn] 密钥池为空，HTTP 服务当前无鉴权（仅建议本地回环使用）")
            # Authenticate before recording request metadata. Otherwise an
            # unauthenticated caller could pollute the session registry.
            return BearerAuthMiddleware(SessionTrackingMiddleware(inner))

        app.streamable_http_app = _wrapped_streamable_http_app  # type: ignore[method-assign]
    log(f"已注册 {len(GROUPS) - len(skipped)} 个工具 / {registered_ops} 个 op"
        + (f"；已禁用 {len(skipped)} 组（{'、'.join(skipped)}）"
           if skipped else ""))
    return app


def _register_resources(app: FastMCP) -> None:
    """把契约与用法作为 MCP 资源暴露，宿主可直接读取。"""

    # URI scheme 必须以字母开头（RFC 3986），pydantic 2.13 起对
    # AnyUrl 校验变严格，``CFergo://`` 会直接抛 ValidationError。
    @app.resource("cfergo://contract",
                  name="CFergo-contract",
                  title="CFergo 方法契约",
                  description="全部工具与 op 的机器可读契约（JSON）",
                  mime_type="application/json")
    def _contract_resource() -> str:
        from .ops import GROUPS as groups
        payload = {
            "server": "CFergo-mcp",
            "version": __version__,
            "tools": [group.schema() for group in groups],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @app.resource("cfergo://guide",
                  name="CFergo-guide",
                  title="CFergo 调用指南",
                  description="调用约定与推荐流程（Markdown）",
                  mime_type="text/markdown")
    def _guide_resource() -> str:
        from .docgen import render_guide
        return render_guide()

    @app.resource("cfergo://health",
                  name="CFergo-health",
                  title="CFergo 健康信息",
                  description="服务版本、工具/op 数量与运行状态（JSON）",
                  mime_type="application/json")
    def _health_resource() -> str:
        from .health import health_payload
        return json.dumps(health_payload(), ensure_ascii=False, indent=2)
