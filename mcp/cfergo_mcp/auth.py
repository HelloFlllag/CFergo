# -*- coding: utf-8 -*-
"""HTTP 模式下的 Bearer Token 鉴权（密钥池）。

背景
----
HTTP（streamable-http）模式一旦把 ``--host`` 设为非回环地址，任何人都能连上并
调用全部 292 个 op（含 intrusive / write 类）。本模块提供一个**轻量 ASGI
中间件**，对每个 HTTP 请求校验 ``Authorization: Bearer <token>``：

- 密钥池为空（默认）：放行，行为与旧版一致，避免破坏现有本地回环用法；
- 密钥池非空：请求携带的 token 必须**命中池中任意一个**才放行，否则 401；
  ``/__sessions`` 等管理路由同样受保护；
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


class BearerAuthMiddleware:
    """ASGI 中间件：密钥池非空时强制校验 Bearer，空池则放行。"""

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

    async def __call__(self, scope, receive, send) -> None:
        # 只保护 http 请求；lifespan / websocket 等原样透传
        if scope.get("type") != "http" or not self._tokens:
            await self.app(scope, receive, send)
            return
        supplied = _bearer_from_scope(scope) or ""
        if self._matches(supplied):
            await self.app(scope, receive, send)
            return
        # 401 + WWW-Authenticate，符合 HTTP Bearer 规范
        from starlette.responses import JSONResponse
        response = JSONResponse(
            {"error": "unauthorized",
             "message": "需要 Authorization: Bearer <密钥>（命中密钥池中任意一个）"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)
