# -*- coding: utf-8 -*-
"""HTTP 模式下的 Bearer Token 鉴权（管理员密钥池 + 游客临时密钥）。

背景
----
HTTP（streamable-http）模式一旦把 ``--host`` 设为非回环地址，任何人都能连上并
调用全部 292 个 op（含 intrusive / write 类）。本模块提供一个**轻量 ASGI
中间件**，对每个 HTTP 请求校验 ``Authorization: Bearer <token>``：

- 管理员密钥池为空：放行，行为与旧版一致，避免破坏现有本地回环用法；
- 管理员密钥池非空：请求携带的 token 必须**命中管理员密钥池**或命中
  未撤销 / 未过期 / 未用完次数的**游客临时密钥**才放行，否则 401；
- 游客临时密钥只能访问 MCP 工具端点（``/mcp``）与游客自助端点
  （``/__guest/*``），访问 ``/__health`` / ``/__traces`` / ``/__sessions`` /
  ``/__admin/*`` 等管理路由返回 403；
- 游客自助路由 ``/__guest/policy``、``/__guest/keys``、``/__guest/me`` 无需
  预置 Bearer 即可到达（具体操作在路由内按管理员策略校验）；
- 管理员密钥池为空时保持旧行为（不鉴权），``/__sessions`` 等管理路由同样受保护
  （管理员密钥或游客密钥通过校验后进入下一步，管理路由仅管理员可访问）；
- stdio 模式不会挂载本中间件，零影响。

密钥池与 GUI / CLI 共享配置：读取 ``%APPDATA%/CFergo/config.json`` 的
``mcp_server.auth_tokens``（字符串数组，由 GUI 的密钥池界面维护）。**只读**，
本模块从不写回配置。兼容旧的单值字段 ``mcp_server.auth_token``：若新键缺失，
自动把旧值纳入池中（迁移无需手工干预）。

生成 token 请用 :func:`generate_token`（``secrets.token_urlsafe``）。
比较用 ``hmac.compare_digest`` 防时序侧信道；池中所有元素都参与比较，
避免"命中即提前返回"泄露池中第几个 token 匹配。
"""

from __future__ import annotations

import hmac
import ipaddress
from typing import Any

#: 配置键
_CONFIG_SECTION = "mcp_server"
_CONFIG_KEY = "auth_tokens"          # 新：list[str]
_LEGACY_KEY = "auth_token"           # 旧：str（兼容迁移）


def generate_token(nbytes: int = 32) -> str:
    """生成一个 URL 安全的随机 token（约 43 字符）。"""
    import secrets
    return secrets.token_urlsafe(nbytes)


def is_loopback_host(host: str) -> bool:
    """监听地址是否仅限本机回环（127.0.0.0/8、::1、localhost）。"""
    text = str(host or "").strip().lower().strip("[]")
    if not text:
        return False
    if text == "localhost":
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def normalize_pool(tokens: Any) -> list[str]:
    """把任意输入规整为去重、去空、保持顺序的 token 列表（纯函数）。"""
    if not isinstance(tokens, (list, tuple, set)):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in tokens:
        val = str(item).strip() if item is not None else ""
        if not val or val in seen:
            continue
        seen.add(val)
        out.append(val)
    return out


def read_token_pool() -> list[str]:
    """从共享配置只读地读取密钥池；含旧字段兼容。不可用/为空返回 []。"""
    try:
        from app.store import SettingsStore
        store = SettingsStore(None)
        cfg = store.get(_CONFIG_SECTION, default={}) or {}
        pool = normalize_pool(cfg.get(_CONFIG_KEY))
        if not pool:
            # 兼容旧单值字段：纳入池中（仅内存读取，不写回配置）
            legacy = str(cfg.get(_LEGACY_KEY) or "").strip()
            if legacy:
                pool = [legacy]
        return pool
    except Exception:  # noqa: BLE001  配置不可用时降级为「不鉴权」
        return []


# 供历史调用方兼容：返回池中第一个 token（空池返回空串）。
def _read_token() -> str:
    pool = read_token_pool()
    return pool[0] if pool else ""


def bearer_from_headers(headers: Any) -> str | None:
    """从 Starlette Headers / ASGI headers / 普通 dict 中提取 Bearer token。"""
    if headers is None:
        return None
    try:
        items = headers.items()  # Starlette / dict
    except AttributeError:
        items = []
        for name, value in headers:
            try:
                items.append((name.decode("latin-1") if isinstance(name, bytes) else name,
                              value.decode("latin-1") if isinstance(value, bytes) else value))
            except Exception:  # pragma: no cover
                continue
    for name, value in items:
        try:
            key = str(name).lower()
        except Exception:  # pragma: no cover
            continue
        if key != "authorization":
            continue
        text = str(value).strip()
        parts = text.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
        return None
    return None


def _bearer_from_scope(scope: dict) -> str | None:
    """从 ASGI scope 的 Authorization 头提取 Bearer token。"""
    headers = scope.get("headers") or []
    for name, value in headers:
        if name.lower() == b"authorization":
            try:
                text = value.decode("latin-1").strip()
            except Exception:  # pragma: no cover
                return None
            parts = text.split(None, 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                return parts[1].strip()
            return None
    return None


#: 游客自助路由：不要求预置 Bearer 即可进入路由，由路由自身按策略 / 密钥校验。
_PUBLIC_GUEST_PREFIX = "/__guest"

#: 游客密钥（带 Bearer 或未带）可访问的路径：MCP 端点（streamable-http）与游客路由。
_GUEST_ALLOWED_PREFIXES = ("/mcp", "/__guest")


class BearerAuthMiddleware:
    """ASGI 中间件：管理员密钥池非空时强制校验管理员 / 游客密钥，空池则放行。"""

    def __init__(self, app, tokens: list[str] | None = None) -> None:
        self.app = app
        # None 表示运行时从配置读取（进程启动时快照一次，避免每请求读盘）
        self._tokens = tuple(normalize_pool(tokens)) if tokens is not None \
            else tuple(read_token_pool())

    @property
    def enabled(self) -> bool:
        return bool(self._tokens)

    @property
    def count(self) -> int:
        return len(self._tokens)

    def _matches(self, supplied: str) -> bool:
        """比对整个池；用 max() 聚合而非 any() 提前返回，避免时序侧信道。"""
        if not supplied or not self._tokens:
            return False
        result = False
        for token in self._tokens:
            # = 短路求值：用 |= 保证每次比较都执行
            result |= hmac.compare_digest(supplied, token)
        return result

    @staticmethod
    def _is_public_guest_path(path: str) -> bool:
        return path == _PUBLIC_GUEST_PREFIX or path.startswith(_PUBLIC_GUEST_PREFIX + "/")

    @staticmethod
    def _guest_path_allowed(path: str) -> bool:
        for prefix in _GUEST_ALLOWED_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                return True
        return False

    async def __call__(self, scope, receive, send) -> None:
        # 只保护 http 请求；lifespan / websocket 等原样透传
        if scope.get("type") != "http" or not self._tokens:
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "")
        # 游客自助路由（策略查询 / 申请密钥 / 查询自己的密钥）：由路由内校验
        if self._is_public_guest_path(path):
            await self.app(scope, receive, send)
            return
        supplied = _bearer_from_scope(scope) or ""
        identity: dict[str, Any] | None = None
        if self._matches(supplied):
            identity = {"type": "admin", "key_id": "admin", "name": "admin"}
        elif supplied:
            from . import guest
            result = guest.resolve_request(supplied)
            if result.get("ok"):
                identity = dict(result.get("identity") or {})
            else:
                status = int(result.get("http_status") or 401)
                await _json_error(scope, receive, send, status,
                                  str(result.get("code") or "unauthorized"),
                                  str(result.get("message") or "密钥无效"),
                                  www_authenticate=True)
                return
        if identity is None:
            await _json_error(
                scope, receive, send, 401, "unauthorized",
                "需要 Authorization: Bearer <密钥>（管理员密钥或有效的临时密钥）",
                www_authenticate=True)
            return
        if identity.get("type") == "guest" and not self._guest_path_allowed(path):
            await _json_error(
                scope, receive, send, 403, "forbidden",
                "临时密钥只能访问 MCP 工具端点 /mcp 与游客端点 /__guest/*")
            return
        # 把身份写入 ASGI state，供内层 SessionTrackingMiddleware / 路由读取
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["cfergo_auth"] = identity
        await self.app(scope, receive, send)


async def _json_error(scope, receive, send, status: int, code: str,
                      message: str, *, www_authenticate: bool = False) -> None:
    from starlette.responses import JSONResponse
    headers = {"WWW-Authenticate": "Bearer"} if www_authenticate else None
    response = JSONResponse(
        {"error": code, "message": message}, status_code=status, headers=headers)
    await response(scope, receive, send)
