#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CFergo MCP 容器启动器 + Web 管理后台。

职责
----
1. 首次启动时初始化配置：生成初始 MCP API 密钥（``mcp_server.auth_tokens``），
   生成 Web 管理后台随机密码并把**初始密码打印到容器日志**；
2. 以子进程方式拉起 MCP streamable-http 服务（默认 ``0.0.0.0:8000/mcp``），
   日志直接继承容器 stdout/stderr，可在 ``docker logs`` 中查看；
3. 提供 Web 管理后台（默认 ``0.0.0.0:8080``）：
   - 密码登录 + 服务端会话（Cookie，HttpOnly / SameSite=Lax）；
   - 概览：MCP 运行状态、接口地址、健康信息；
   - API 密钥：查看 / 生成 / 自定义 / 删除密钥池（Bearer 鉴权）；
   - MCP 接口：按工具组启用 / 禁用（``mcp_server.disabled_groups``）；
   - 修改密码：校验当前密码后更新 PBKDF2 摘要并注销全部会话；
   - 保存密钥或工具组后自动重启 MCP 子进程使配置生效。

环境变量
--------
``CFERGO_UI_HOST`` / ``CFERGO_UI_PORT``   管理后台监听地址 / 端口（默认 0.0.0.0:8080）
``CFERGO_MCP_HOST`` / ``CFERGO_MCP_PORT`` MCP 服务监听地址 / 端口（默认 0.0.0.0:8000）
``CFERGO_UI_USER``                        管理员用户名（默认 admin）
``CFERGO_UI_PASSWORD``                    指定管理员密码（不设则首次随机生成并打印日志；
                                          设置后每次启动都会以该值重置密码）
``XDG_CONFIG_HOME``                       配置目录（容器内为 /data，配置文件
                                          /data/CFergo/config.json）
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

# ---------------------------------------------------------------------------
# 路径与导入（兼容仓库根目录运行与容器内 /app 运行）
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[2]
WEBUI_DIR = Path(__file__).resolve().parent
MCP_DIR = ROOT / "mcp"
for _path in (str(ROOT), str(MCP_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from starlette.applications import Starlette  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import (  # noqa: E402
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.routing import Mount, Route  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402
import uvicorn  # noqa: E402

from app.store import SettingsStore  # noqa: E402
from cfergo_mcp import __version__ as MCP_VERSION  # noqa: E402
from cfergo_mcp import guest as guest_mod  # noqa: E402
from cfergo_mcp.auth import generate_token, normalize_pool  # noqa: E402
from cfergo_mcp.bootstrap import ALWAYS_ON_GROUPS, log  # noqa: E402
from cfergo_mcp.ops import GROUPS, IMPORT_ERRORS, total_ops  # noqa: E402

# ---------------------------------------------------------------------------
# 常量 / 运行参数
# ---------------------------------------------------------------------------
UI_HOST = os.environ.get("CFERGO_UI_HOST", "0.0.0.0")
UI_PORT = int(os.environ.get("CFERGO_UI_PORT", "8080"))
MCP_HOST = os.environ.get("CFERGO_MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.environ.get("CFERGO_MCP_PORT", "8000"))
ADMIN_USER = os.environ.get("CFERGO_UI_USER", "admin")
SESSION_COOKIE = "cfergo_ui_session"
SESSION_TTL = 12 * 3600
REMEMBER_COOKIE = "cfergo_ui_remember"
REMEMBER_TTL = 30 * 24 * 3600  # 「记住我」30 天
REMEMBER_ISSUER = "cfergo-webui"
PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LEN = 8

#: 自定义头像：只接受常见位图格式的 data URL，限制原始字节大小
AVATAR_DATA_RE = re.compile(
    r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/]+={0,2}$"
)
MAX_AVATAR_BYTES = 512 * 1024

_GROUP_NAMES = [g.name for g in GROUPS]
_GROUP_BY_NAME = {g.name: g for g in GROUPS}

# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
_log_lock = threading.Lock()


def log_line(message: str) -> None:
    """统一输出到容器 stdout（docker logs 可见），带时间戳。"""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with _log_lock:
        print(f"[{stamp}] [CFergo-WebUI] {message}", flush=True)


# ---------------------------------------------------------------------------
# 配置读写（加锁，避免并发请求互相覆盖）
# ---------------------------------------------------------------------------
_store_lock = threading.RLock()


def _update_store(mutator):
    """读取最新配置 → 执行 mutator(store) → 落盘，返回 mutator 的返回值。"""
    with _store_lock:
        try:
            from app.store import config_lock
            lock_cm = config_lock()
        except Exception:  # noqa: BLE001 - 旧版本无跨进程锁时降级为进程内锁
            lock_cm = contextlib.nullcontext()
        with lock_cm:
            store = SettingsStore(None)
            result = mutator(store)
            store.save()
            return result


def read_tokens() -> list[str]:
    with _store_lock:
        store = SettingsStore(None)
        cfg = store.get("mcp_server", default={}) or {}
        return normalize_pool(cfg.get("auth_tokens"))


def read_disabled_groups() -> set[str]:
    with _store_lock:
        store = SettingsStore(None)
        cfg = store.get("mcp_server", default={}) or {}
        raw = cfg.get("disabled_groups") or []
        if isinstance(raw, str):
            raw = [raw]
        return {name for name in raw if isinstance(name, str)}


# ---------------------------------------------------------------------------
# 密码 / 会话
# ---------------------------------------------------------------------------
def _hash_password(password: str, salt_hex: str, iterations: int) -> str:
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iterations
    )
    return digest.hex()


def _set_password(store, password: str) -> None:
    salt = secrets.token_bytes(16).hex()
    digest = _hash_password(password, salt, PBKDF2_ITERATIONS)
    store.setv(
        {
            "hash": digest,
            "salt": salt,
            "iterations": PBKDF2_ITERATIONS,
            "updated_at": int(time.time()),
        },
        "webui",
        "password",
    )


def _verify_password(store, password: str) -> bool:
    cfg = (store.get("webui", default={}) or {}).get("password") or {}
    digest = str(cfg.get("hash") or "")
    salt = str(cfg.get("salt") or "")
    try:
        iterations = int(cfg.get("iterations") or 0)
    except (TypeError, ValueError):
        iterations = 0
    if not digest or not salt or iterations <= 0:
        return False
    try:
        candidate = _hash_password(password, salt, iterations)
    except ValueError:
        return False
    return hmac.compare_digest(candidate, digest)


_sessions_lock = threading.Lock()
_sessions: dict[str, dict] = {}
_remember_lock = threading.Lock()
_revoked_remember: set[str] = set()


def create_session(user: str) -> str:
    token = secrets.token_urlsafe(32)
    with _sessions_lock:
        _sessions[token] = {"user": user, "expires": time.time() + SESSION_TTL}
    return token


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _remember_secret() -> bytes:
    """读取（必要时生成并持久化）「记住我」JWT 的 HS256 签名密钥。"""
    with _store_lock:
        store = SettingsStore(None)
        secret = str((store.get("webui", default={}) or {}).get("jwt_secret") or "")
        if not secret:
            secret = secrets.token_hex(32)
            store.setv(secret, "webui", "jwt_secret")
            store.save()
        return secret.encode("utf-8")


def _password_fingerprint(store) -> str:
    """当前密码摘要的指纹：改密后旧「记住我」令牌自动失效。"""
    cfg = (store.get("webui", default={}) or {}).get("password") or {}
    digest = str(cfg.get("hash") or "")
    return hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16]


def create_remember_token(user: str) -> str:
    """签发「记住我」JWT（HS256）：sub / iat / exp / jti / pwf。"""
    now = int(time.time())
    with _store_lock:
        store = SettingsStore(None)
        payload = {
            "sub": user,
            "iat": now,
            "exp": now + REMEMBER_TTL,
            "jti": secrets.token_hex(12),
            "pwf": _password_fingerprint(store),
            "iss": REMEMBER_ISSUER,
        }
    secret = _remember_secret()
    header = {"alg": "HS256", "typ": "JWT"}
    head = _b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    body = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{head}.{body}".encode("ascii")
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{head}.{body}.{_b64url_encode(signature)}"


def _remember_payload(token: str) -> dict | None:
    """解析 JWT 载荷（不校验签名，仅用于读取 jti 等非安全字段）。"""
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(_b64url_decode(parts[1]))
    except Exception:  # noqa: BLE001
        return None
    return payload if isinstance(payload, dict) else None


def verify_remember_token(token: str) -> str | None:
    """校验「记住我」JWT：HS256 签名、过期时间、管理员身份、密码指纹与吊销表。"""
    if not token or token.count(".") != 2:
        return None
    head, body, sig_text = token.split(".")
    try:
        header = json.loads(_b64url_decode(head))
        payload = json.loads(_b64url_decode(body))
        signature = _b64url_decode(sig_text)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(header, dict) or header.get("alg") != "HS256" \
            or header.get("typ") != "JWT":
        return None
    if not isinstance(payload, dict):
        return None
    secret = _remember_secret()
    expected = hmac.new(
        secret, f"{head}.{body}".encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        exp = float(payload.get("exp") or 0)
        iat = float(payload.get("iat") or 0)
    except (TypeError, ValueError):
        return None
    now = time.time()
    if exp <= now or iat > now + 300:
        return None
    if payload.get("iss") != REMEMBER_ISSUER:
        return None
    user = str(payload.get("sub") or "")
    if user != ADMIN_USER:
        return None
    with _store_lock:
        store = SettingsStore(None)
        if not hmac.compare_digest(
            str(payload.get("pwf") or ""), _password_fingerprint(store)
        ):
            return None
    jti = str(payload.get("jti") or "")
    with _remember_lock:
        if jti and jti in _revoked_remember:
            return None
    return user


def _revoke_remember(token: str | None) -> None:
    """把「记住我」令牌的 jti 加入吊销表（登出时调用）。"""
    payload = _remember_payload(token or "")
    if not payload:
        return
    jti = str(payload.get("jti") or "")
    if not jti:
        return
    with _remember_lock:
        if len(_revoked_remember) > 10000:
            _revoked_remember.clear()
        _revoked_remember.add(jti)


def session_user(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with _sessions_lock:
            info = _sessions.get(token)
            if info:
                if info["expires"] >= time.time():
                    return info["user"]
                _sessions.pop(token, None)
    # 会话过期或缺失时回退到「记住我」JWT Cookie（30 天）
    remember = request.cookies.get(REMEMBER_COOKIE)
    if remember:
        return verify_remember_token(remember)
    return None


def drop_session(request: Request) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with _sessions_lock:
            _sessions.pop(token, None)
    _revoke_remember(request.cookies.get(REMEMBER_COOKIE))


def clear_sessions() -> None:
    with _sessions_lock:
        _sessions.clear()
    with _remember_lock:
        _revoked_remember.clear()


# 登录失败限速：同一 IP 连续失败 5 次锁定 30 秒
_fail_lock = threading.Lock()
_login_failures: dict[str, dict] = {}
_MAX_FAILURES = 5
_LOCK_SECONDS = 30


def _login_locked(ip: str) -> int:
    with _fail_lock:
        info = _login_failures.get(ip)
        if not info:
            return 0
        if info["count"] >= _MAX_FAILURES and info["until"] > time.time():
            return int(info["until"] - time.time()) + 1
        if info["until"] <= time.time() and info["count"] >= _MAX_FAILURES:
            _login_failures.pop(ip, None)
        return 0


def _record_login_failure(ip: str) -> None:
    with _fail_lock:
        info = _login_failures.setdefault(ip, {"count": 0, "until": 0})
        info["count"] += 1
        if info["count"] >= _MAX_FAILURES:
            info["until"] = time.time() + _LOCK_SECONDS


def _reset_login_failures(ip: str) -> None:
    with _fail_lock:
        _login_failures.pop(ip, None)


# ---------------------------------------------------------------------------
# MCP 子进程管理
# ---------------------------------------------------------------------------
class McpSupervisor:
    """拉起 / 停止 / 重启 MCP HTTP 服务子进程，日志继承容器标准输出。"""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._state_lock = threading.Lock()
        self._op_lock = threading.Lock()
        self._started_at: float | None = None
        self._restart_count = 0
        self._ready = False
        self._last_error = ""

    def _command(self) -> list[str]:
        return [
            sys.executable,
            str(MCP_DIR / "server.py"),
            "--http",
            "--host",
            MCP_HOST,
            "--port",
            str(MCP_PORT),
        ]

    def start(self, wait: bool = True) -> bool:
        with self._state_lock:
            if self._proc is not None and self._proc.poll() is None:
                proc = self._proc
            else:
                env = os.environ.copy()
                env.setdefault("PYTHONUNBUFFERED", "1")
                env.setdefault("PYTHONIOENCODING", "utf-8")
                log_line("启动 MCP HTTP 服务：" + " ".join(self._command()))
                self._proc = subprocess.Popen(self._command(), cwd=str(ROOT), env=env)
                self._started_at = time.time()
                self._last_error = ""
                self._ready = False
                proc = self._proc
        if wait:
            return self.wait_ready(proc)
        return True

    def wait_ready(self, proc: subprocess.Popen | None = None, timeout: float = 25.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            p = proc or self._proc
            if p is None or p.poll() is not None:
                code = p.returncode if p is not None else "N/A"
                with self._state_lock:
                    self._ready = False
                    self._last_error = f"MCP 进程已退出（退出码 {code}）"
                log_line(self._last_error)
                return False
            try:
                with socket.create_connection(("127.0.0.1", MCP_PORT), timeout=0.5):
                    with self._state_lock:
                        self._ready = True
                    log_line(f"MCP 服务已就绪：http://{MCP_HOST}:{MCP_PORT}/mcp")
                    return True
            except OSError:
                time.sleep(0.2)
        with self._state_lock:
            self._ready = False
            self._last_error = "等待 MCP 服务就绪超时"
        log_line(self._last_error)
        return False

    def stop(self) -> None:
        with self._state_lock:
            proc = self._proc
            self._proc = None
            self._ready = False
        if proc is not None and proc.poll() is None:
            log_line("停止 MCP 服务…")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    def restart(self) -> bool:
        """重启 MCP 子进程（配置变更后调用），返回是否就绪。"""
        with self._op_lock:
            self.stop()
            with self._state_lock:
                self._restart_count += 1
            self.start(wait=False)
            return self.wait_ready()

    def status(self) -> dict:
        with self._state_lock:
            proc = self._proc
            running = proc is not None and proc.poll() is None
            ready = running and self._ready
            return {
                "running": running,
                "ready": ready,
                "pid": proc.pid if running else None,
                "started_at": self._started_at,
                "restart_count": self._restart_count,
                "last_error": self._last_error,
                "exit_code": proc.poll() if proc is not None else None,
            }


supervisor = McpSupervisor()


def fetch_mcp_health() -> dict | None:
    """用第一把密钥访问 MCP 的 /__health（用于后台展示运行详情）。"""
    tokens = read_tokens()
    if not tokens:
        return None
    req = urllib.request.Request(
        f"http://127.0.0.1:{MCP_PORT}/__health",
        headers={"Authorization": f"Bearer {tokens[0]}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - 健康检查失败不影响后台
        return None


def fetch_mcp_traces(query: dict[str, str] | None = None) -> dict | None:
    """用第一把密钥访问 MCP 的 /__traces（调用轨迹只读端点）。"""
    tokens = read_tokens()
    if not tokens:
        return None
    params = {k: v for k, v in (query or {}).items() if v not in (None, "")}
    url = f"http://127.0.0.1:{MCP_PORT}/__traces"
    if params:
        url += "?" + urlencode(params)
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {tokens[0]}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
            return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001 - 轨迹不可用不影响后台其他页面
        return None


# ---------------------------------------------------------------------------
# 首次启动初始化
# ---------------------------------------------------------------------------
def bootstrap_config() -> None:
    """初始化密钥池 / 监听配置 / 管理密码；初始密码打印到容器日志。"""
    env_password = os.environ.get("CFERGO_UI_PASSWORD", "")
    with _store_lock:
        store = SettingsStore(None)
        changed = False

        cfg = store.get("mcp_server", default={}) or {}
        tokens = normalize_pool(cfg.get("auth_tokens"))
        if not tokens:
            token = generate_token()
            store.setv([token], "mcp_server", "auth_tokens")
            changed = True
            log_line("=" * 68)
            log_line("首次启动：已生成初始 MCP API 密钥（Bearer 鉴权）")
            log_line(f"  MCP 接口 : http://<本机IP>:{MCP_PORT}/mcp")
            log_line(f"  初始密钥 : {token}")
            log_line("  提示：登录 Web 管理后台后可在「API 密钥」页查看/轮换/删除。")
            log_line("=" * 68)

        if cfg.get("host") != MCP_HOST or cfg.get("port") != MCP_PORT:
            store.setv(MCP_HOST, "mcp_server", "host")
            store.setv(MCP_PORT, "mcp_server", "port")
            changed = True

        webui = store.get("webui", default={}) or {}
        pwd = webui.get("password") or {}
        has_password = bool(pwd.get("hash"))
        if not str(webui.get("jwt_secret") or ""):
            # 「记住我」JWT 的签名密钥：持久化到 /data，容器重启后 Cookie 仍有效
            store.setv(secrets.token_hex(32), "webui", "jwt_secret")
            changed = True
        if env_password:
            _set_password(store, env_password)
            changed = True
            log_line("=" * 68)
            log_line("Web 管理后台已按环境变量 CFERGO_UI_PASSWORD 重置密码")
            log_line(f"  地址   : http://<本机IP>:{UI_PORT}/")
            log_line(f"  用户名 : {ADMIN_USER}")
            log_line(f"  密码   : {env_password}")
            log_line("=" * 68)
        elif not has_password:
            password = secrets.token_urlsafe(12)
            _set_password(store, password)
            changed = True
            log_line("=" * 68)
            log_line("CFergo Web 管理后台已启动（首次启动，生成随机管理员密码）")
            log_line(f"  地址     : http://<本机IP>:{UI_PORT}/")
            log_line(f"  用户名   : {ADMIN_USER}")
            log_line(f"  初始密码 : {password}")
            log_line("  说明     : 该密码仅在首次生成时输出到容器日志；")
            log_line("             登录后请点击左下角头像修改密码 / 自定义头像。")
            log_line("=" * 68)
        else:
            log_line(
                f"Web 管理后台使用已保存的管理员密码（用户名 {ADMIN_USER}）；"
                "如需重置请设置环境变量 CFERGO_UI_PASSWORD 或删除 /data/CFergo/config.json"
            )

        if changed:
            store.save()
            log_line(f"配置已保存：{store.path}")


# ---------------------------------------------------------------------------
# 模板辅助
# ---------------------------------------------------------------------------
def esc(value) -> str:
    return html.escape(str(value), quote=True)


def redirect(url: str, msg: str | None = None, level: str = "ok") -> RedirectResponse:
    if msg:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urlencode({'msg': msg, 'level': level})}"
    return RedirectResponse(url, status_code=303)


def get_msg(request: Request) -> tuple[str | None, str]:
    return request.query_params.get("msg"), request.query_params.get("level", "ok")


NAV_ITEMS = [
    ("/", "概览", "dashboard"),
    ("/keys", "API 密钥", "keys"),
    ("/tools", "MCP 接口", "tools"),
    ("/traces", "调用轨迹", "traces"),
]

# 内联 SVG 线性图标（统一 24 viewBox / 1.8 描边，随文字颜色变化）
_NAV_ICONS = {
    "dashboard": (
        '<rect x="3.5" y="3.5" width="7" height="7" rx="2"/>'
        '<rect x="13.5" y="3.5" width="7" height="7" rx="2"/>'
        '<rect x="3.5" y="13.5" width="7" height="7" rx="2"/>'
        '<rect x="13.5" y="13.5" width="7" height="7" rx="2"/>'
    ),
    "keys": (
        '<circle cx="8" cy="15.5" r="4"/>'
        '<path d="M11 12.5 20 3.5M16.5 7l3 3M14 9.5l2 2"/>'
    ),
    "tools": (
        '<path d="M9 3v6M15 3v6"/>'
        '<path d="M7 9h10v2.5a5 5 0 0 1-5 5 5 5 0 0 1-5-5V9z"/>'
        '<path d="M12 16.5V21"/>'
    ),
    "traces": (
        '<path d="M4 6h16M4 12h10M4 18h7"/>'
        '<circle cx="18.5" cy="16.5" r="2.5"/>'
        '<path d="M20.5 18.5 22.5 20.5"/>'
    ),
}


def _nav_icon(key: str) -> str:
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
        'aria-hidden="true" focusable="false">'
        f"{_NAV_ICONS.get(key, '')}</svg>"
    )


def _flash(msg: str, level: str) -> str:
    if not msg:
        return ""
    error = level == "error"
    css = "flash error" if error else "flash ok"
    role = "alert" if error else "status"
    icon = "!" if error else "✓"
    return (
        f'<div class="{css}" role="{role}">'
        f'<span class="flash-icon" aria-hidden="true">{icon}</span>'
        f"<span>{esc(msg)}</span></div>"
    )


def _valid_avatar(value: str) -> bool:
    """校验头像 data URL：常见位图格式、合法 base64、大小受限。"""
    text = (value or "").strip()
    if not text or len(text) > MAX_AVATAR_BYTES * 2:
        return False
    if not AVATAR_DATA_RE.match(text):
        return False
    try:
        raw = base64.b64decode(text.split(",", 1)[1], validate=True)
    except Exception:  # noqa: BLE001
        return False
    return 0 < len(raw) <= MAX_AVATAR_BYTES


def read_avatar() -> str:
    """读取已保存的自定义头像 data URL（无效 / 未设置返回空串）。"""
    with _store_lock:
        store = SettingsStore(None)
        value = str((store.get("webui", default={}) or {}).get("avatar") or "")
    return value if _valid_avatar(value) else ""


def _avatar_html(user: str, cls: str = "", label: str = "") -> str:
    """头像 HTML：有自定义头像时渲染图片，否则回退为用户名首字母。"""
    avatar = read_avatar()
    extra = f" {cls}" if cls else ""
    if avatar:
        return (
            f'<img class="avatar{extra}" src="{esc(avatar)}" '
            f'alt="{esc(label or user)}">'
        )
    return (
        f'<span class="avatar{extra}" aria-hidden="true">'
        f"{esc(user[:1].upper())}</span>"
    )


def _account_modal(user: str) -> str:
    """点击头像后展示的居中账号弹窗：自定义头像 + 修改管理员密码。"""
    avatar_lg = _avatar_html(user, "avatar-lg", "当前头像")
    return f"""
<div class="modal-backdrop" id="account-modal" hidden>
  <div class="modal" role="dialog" aria-modal="true" aria-labelledby="account-title">
    <div class="modal-head">
      <h2 id="account-title">账号设置</h2>
      <button class="modal-close" type="button" data-account-close aria-label="关闭">×</button>
    </div>
    <div class="modal-body">
      <section class="modal-section">
        <h3>自定义头像</h3>
        <div class="avatar-editor">
          <span class="avatar-preview" id="avatar-preview">{avatar_lg}</span>
          <form method="post" action="/profile/avatar" class="avatar-form" id="avatar-form">
            <input type="hidden" name="avatar" id="avatar-data" value="">
            <input type="hidden" name="next" value="/">
            <label class="btn small file-btn">选择图片
              <input type="file" id="avatar-file" accept="image/png,image/jpeg,image/webp,image/gif">
            </label>
            <button class="btn primary small" type="submit" id="avatar-save" disabled>保存头像</button>
            <button class="btn small" type="submit" name="reset" value="1">恢复默认</button>
          </form>
        </div>
        <p class="muted small-text">支持 PNG / JPG / WebP / GIF，选择后自动裁剪缩放为 256×256 再上传。</p>
      </section>
      <section class="modal-section">
        <h3>修改管理员密码</h3>
        <p class="muted small-text">当前登录用户：<b>{esc(user)}</b>。修改成功后全部会话失效，需要使用新密码重新登录。</p>
        <form method="post" action="/security/password" class="form" id="password-form">
          <input type="hidden" name="next" value="/">
          <label>当前密码<input type="password" name="current" autocomplete="current-password" required></label>
          <label>新密码（至少 {MIN_PASSWORD_LEN} 位）<input type="password" name="new_password" autocomplete="new-password" minlength="{MIN_PASSWORD_LEN}" required></label>
          <label>确认新密码<input type="password" name="confirm" autocomplete="new-password" minlength="{MIN_PASSWORD_LEN}" required></label>
          <button class="btn primary" type="submit">修改密码</button>
        </form>
      </section>
    </div>
  </div>
</div>
"""


def layout(title: str, active: str, user: str, body: str, msg: str | None = None,
           level: str = "ok", auto_refresh: int = 0) -> str:
    nav_parts = []
    for href, label, key in NAV_ITEMS:
        is_active = key == active
        current = ' aria-current="page"' if is_active else ""
        nav_parts.append(
            f'<a class="nav-item{" active" if is_active else ""}" href="{href}"{current}>'
            f"{_nav_icon(key)}<span>{label}</span></a>"
        )
    nav_html = "".join(nav_parts)
    flash = _flash(msg or "", level)
    avatar = _avatar_html(user)
    refresh_meta = (
        f'<meta http-equiv="refresh" content="{int(auto_refresh)}">'
        if auto_refresh > 0 else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{esc(title)} · CFergo MCP 管理后台</title>
<link rel="stylesheet" href="/static/admin.css">
{refresh_meta}
</head>
<body>
<div class="shell">
  <aside class="sidebar">
    <div class="brand">
      <div>
        <div class="brand-name">CFergo</div>
        <div class="brand-sub">MCP 控制台</div>
      </div>
    </div>
    <nav class="nav">{nav_html}</nav>
    <div class="sidebar-foot">
      <button class="user-chip" type="button" data-account-open aria-haspopup="dialog" title="账号设置：自定义头像 / 修改密码">
        {avatar}
        <span class="user-name">{esc(user)}</span>
        <svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M6 9l6 6 6-6"/></svg>
      </button>
      <form method="post" action="/logout"><button class="btn ghost small" type="submit">退出登录</button></form>
    </div>
  </aside>
  <main class="main">
    <header class="topbar">
      <div class="topbar-left">
        <span class="mobile-brand" aria-hidden="true">C</span>
        <h1>{esc(title)}</h1>
      </div>
      <div class="topbar-right">
        <span class="mobile-user">
          <button class="mobile-avatar" type="button" data-account-open aria-haspopup="dialog" aria-label="账号设置" title="账号设置">{avatar}</button>
          <form method="post" action="/logout"><button class="btn ghost small" type="submit">退出登录</button></form>
        </span>
        <span class="ver-pill">v{esc(MCP_VERSION)}</span>
      </div>
    </header>
    {flash}
    {body}
  </main>
</div>
{_account_modal(user)}
<script src="/static/admin.js"></script>
</body>
</html>"""


def login_page(msg: str | None = None, level: str = "ok", username: str = "") -> str:
    flash = _flash(msg or "", level)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>登录 · CFergo MCP 管理后台</title>
<link rel="stylesheet" href="/static/admin.css">
</head>
<body class="login-body">
<div class="login-wrap">
  <div class="login-card">
    <div class="login-logo">C</div>
    <h1>CFergo 管理后台</h1>
    <p class="muted">MCP 服务 · 接口与密钥管理</p>
    {flash}
    <form method="post" action="/login" class="form">
      <input type="hidden" name="next" value="{esc('/')}">
      <label>用户名<input name="username" autocomplete="username" value="{esc(username)}" required autofocus></label>
      <label>密码<input name="password" type="password" autocomplete="current-password" required></label>
      <label class="remember-row"><input type="checkbox" name="remember" value="1"> 记住我 30 天</label>
      <button class="btn primary block" type="submit">登录</button>
    </form>
    <p class="login-hint">初始密码已打印在容器日志中：<code>docker logs &lt;容器名&gt;</code></p>
    <p class="login-hint">游客需要临时密钥？<a href="/guest">前往申请</a>（范围与次数由管理员策略约束）</p>
  </div>
</div>
</body>
</html>"""


def fmt_time(ts: float | None) -> str:
    if not ts:
        return "—"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


# ---------------------------------------------------------------------------
# 页面：登录 / 登出
# ---------------------------------------------------------------------------
async def login_get(request: Request) -> Response:
    if session_user(request):
        return redirect("/")
    msg, level = get_msg(request)
    return HTMLResponse(login_page(msg, level))


async def login_post(request: Request) -> Response:
    form = await read_form(request)
    username = (form.get("username") or "").strip()
    password = form.get("password") or ""
    nxt = _safe_next(form.get("next"))
    remember = (form.get("remember") or "").strip().lower() in ("1", "on", "true", "yes")
    ip = request.client.host if request.client else "unknown"
    locked = _login_locked(ip)
    if locked:
        return HTMLResponse(login_page(f"登录失败次数过多，请 {locked} 秒后再试", "error", username), status_code=429)
    store = SettingsStore(None)
    ok = username == ADMIN_USER and _verify_password(store, password)
    if not ok:
        _record_login_failure(ip)
        return HTMLResponse(login_page("用户名或密码错误", "error", username), status_code=401)
    _reset_login_failures(ip)
    token = create_session(username)
    log_line(f"管理后台登录成功：{username}（{ip}）")
    resp = RedirectResponse(nxt, status_code=303)
    resp.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite="lax", path="/"
    )
    if remember:
        resp.set_cookie(
            REMEMBER_COOKIE,
            create_remember_token(username),
            max_age=REMEMBER_TTL,
            httponly=True,
            samesite="lax",
            path="/",
        )
        log_line(f"已为 {username} 签发「记住我」JWT Cookie（30 天）")
    return resp


async def logout_post(request: Request) -> Response:
    drop_session(request)
    resp = redirect("/login", "已退出登录")
    resp.delete_cookie(SESSION_COOKIE, path="/")
    resp.delete_cookie(REMEMBER_COOKIE, path="/")
    return resp


# ---------------------------------------------------------------------------
# 通用请求辅助
# ---------------------------------------------------------------------------
def _safe_next(value: str | None) -> str:
    """只允许站内相对路径作为登录 / 操作后的跳转目标。"""
    nxt = (value or "").strip()
    if not nxt.startswith("/") or nxt.startswith("//") or nxt.startswith("/\\"):
        return "/"
    return nxt


async def read_form(request: Request) -> dict[str, str]:
    raw = (await request.body()).decode("utf-8", "replace")
    parsed = parse_qs(raw, keep_blank_values=True)
    return {k: v[-1] for k, v in parsed.items()}


async def read_form_multi(request: Request) -> dict[str, list[str]]:
    raw = (await request.body()).decode("utf-8", "replace")
    return parse_qs(raw, keep_blank_values=True)


def require_user(request: Request) -> str | RedirectResponse:
    user = session_user(request)
    if not user:
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)
    return user


def _public_host(request: Request) -> str:
    host = request.headers.get("host", "") or "127.0.0.1"
    if host.startswith("["):
        hostname = host.split("]")[0] + "]"
    else:
        hostname = host.rsplit(":", 1)[0] if ":" in host else host
    return hostname or "127.0.0.1"


# ---------------------------------------------------------------------------
# 页面：概览
# ---------------------------------------------------------------------------
def _risk_badges(risks) -> str:
    return "".join(f'<span class="badge risk-{esc(r)}">{esc(r)}</span>' for r in risks)


async def dashboard(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    st = supervisor.status()
    health = await run_in_threadpool(fetch_mcp_health)
    tokens = await run_in_threadpool(read_tokens)
    disabled = await run_in_threadpool(read_disabled_groups)
    enabled_count = len([g for g in GROUPS if g.name not in disabled or g.name in ALWAYS_ON_GROUPS])
    host = _public_host(request)

    status_cls = "ok" if st["ready"] else ("warn" if st["running"] else "bad")
    status_text = "运行中" if st["ready"] else ("启动中 / 未就绪" if st["running"] else "已停止")
    health_line = ""
    if health:
        health_line = (
            f'<div class="kv"><span>MCP 版本</span><b>{esc(health.get("version", "—"))}</b></div>'
            f'<div class="kv"><span>已注册工具 / op</span><b>{esc(health.get("tool_count", "—"))} / {esc(health.get("op_count", "—"))}</b></div>'
            f'<div class="kv"><span>Bearer 鉴权</span><b>{"已启用" if health.get("auth_required") else "未启用"}</b></div>'
            f'<div class="kv"><span>活跃连接</span><b>{esc(health.get("sessions", 0))}</b></div>'
        )
    else:
        health_line = '<div class="kv"><span>健康检查</span><b>暂时不可用</b></div>'
    err_html = ""
    if st["last_error"]:
        err_html = f'<div class="flash error">最近错误：{esc(st["last_error"])}</div>'

    endpoint = f"http://{host}:{MCP_PORT}/mcp"
    health_url = f"http://{host}:{MCP_PORT}/__health"
    sessions_url = f"http://{host}:{MCP_PORT}/__sessions"
    traces_url = f"http://{host}:{MCP_PORT}/__traces"

    body = f"""
{err_html}
<div class="grid stats">
  <div class="card stat">
    <div class="stat-label">MCP 服务</div>
    <div class="stat-value"><span class="dot {status_cls}"></span><span id="mcp-status">{status_text}</span></div>
    <div class="stat-sub">PID {esc(st["pid"] or "—")} · 重启 {esc(st["restart_count"])} 次</div>
  </div>
  <div class="card stat">
    <div class="stat-label">工具组</div>
    <div class="stat-value">{enabled_count} <small>/ {len(GROUPS)}</small></div>
    <div class="stat-sub">共 {total_ops()} 个 op</div>
  </div>
  <div class="card stat">
    <div class="stat-label">API 密钥</div>
    <div class="stat-value">{len(tokens)}</div>
    <div class="stat-sub">命中任意一把即可访问</div>
  </div>
  <div class="card stat">
    <div class="stat-label">MCP 端口</div>
    <div class="stat-value">{MCP_PORT}</div>
    <div class="stat-sub">streamable-http</div>
  </div>
</div>

<div class="grid two">
  <section class="card">
    <h2>MCP 接口</h2>
    <p class="muted">MCP 服务默认随容器启动（streamable-http），所有请求需携带 <code>Authorization: Bearer &lt;密钥&gt;</code>。</p>
    <div class="copy-row"><code>{esc(endpoint)}</code><button class="btn small" data-copy="{esc(endpoint)}">复制</button></div>
    <div class="kv"><span>健康检查</span><code>{esc(health_url)}</code></div>
    <div class="kv"><span>活跃连接</span><code>{esc(sessions_url)}</code></div>
    <div class="kv"><span>调用轨迹</span><code>{esc(traces_url)}</code></div>
    <div class="kv"><span>传输方式</span><b>streamable-http</b></div>
    <form method="post" action="/mcp/restart" style="margin-top:14px">
      <button class="btn" type="submit">重启 MCP 服务</button>
      <span class="muted small-text">保存密钥或工具组配置后会自动重启</span>
    </form>
  </section>

  <section class="card">
    <h2>运行详情</h2>
    <div class="kv"><span>启动时间</span><b>{esc(fmt_time(st["started_at"]))}</b></div>
    <div class="kv"><span>监听地址</span><b>{esc(MCP_HOST)}:{MCP_PORT}</b></div>
    {health_line}
    <div class="kv"><span>配置文件</span><code>/data/CFergo/config.json</code></div>
  </section>
</div>

<section class="card">
  <h2>连接示例</h2>
  <p class="muted">在 MCP 宿主（Cursor / Cherry Studio / 自研 Agent）中选择 <b>streamable-http</b>，URL 填上面的 MCP 接口，并在请求头加入 Bearer 密钥。命令行自检示例：</p>
  <pre class="code">curl -s {esc(health_url)} \\
  -H "Authorization: Bearer &lt;你的密钥&gt;"</pre>
  <p class="muted">密钥在 <a href="/keys">API 密钥</a> 页管理；工具组在 <a href="/tools">MCP 接口</a> 页启停；调用记录见 <a href="/traces">调用轨迹</a> 页。</p>
</section>
"""
    return HTMLResponse(layout("概览", "dashboard", user, body, msg, level))


async def mcp_restart(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    ok = await run_in_threadpool(supervisor.restart)
    if ok:
        return redirect("/", "MCP 服务已重启并就绪")
    return redirect("/", f"MCP 重启失败：{supervisor.status()['last_error']}", "error")


# ---------------------------------------------------------------------------
# 页面：API 密钥（管理员固定密钥 + 游客 / 临时密钥）
# ---------------------------------------------------------------------------
_GUEST_STATUS = {
    "active": ("有效", "risk-safe"),
    "key_revoked": ("已撤销", "risk-intrusive"),
    "key_not_yet_valid": ("未生效", "risk-write"),
    "key_expired": ("已过期", "risk-write"),
    "quota_exceeded": ("次数耗尽", "risk-write"),
}


def _scope_text(specs) -> str:
    items = list(specs or [])
    if not items:
        return "—"
    if guest_mod.ALL_TOOLS in items:
        text = "*（管理员允许的全部工具）"
    else:
        text = ", ".join(str(item) for item in items)
    return f'<code>{esc(text)}</code>'


def _guest_policy_form(policy: dict) -> str:
    group_names = [g.name for g in GROUPS]
    allow_all = guest_mod.ALL_TOOLS in policy["allowed_tools"]
    selected = set(policy["allowed_tools"])
    extra_ops = [spec for spec in policy["allowed_tools"] if "/" in spec]
    boxes = []
    for name in group_names:
        checked = " checked" if (allow_all or name in selected) else ""
        boxes.append(
            f'<label class="check-chip"><input type="checkbox" name="groups" '
            f'value="{esc(name)}"{checked}>{esc(name)}</label>'
        )
    return f"""
<section class="card">
  <h2>游客 / 临时密钥策略（管理员约束范围）</h2>
  <p class="muted">游客自助生成的密钥、管理员签发的临时密钥都受此策略约束：
  工具范围取「密钥自身范围 ∩ 本策略范围」，有效期、调用次数等参数会被裁剪进下方区间。
  策略修改**立即生效**（无需重启 MCP），并会同步约束已有临时密钥。</p>
  <form method="post" action="/keys/guest-policy" class="form">
    <label class="check-chip wide">
      <input type="checkbox" name="enabled" value="1"{" checked" if policy["enabled"] else ""}>
      允许游客自助生成密钥（POST /__guest/keys 或 <a href="/guest" target="_blank" rel="noopener">/guest</a> 页面）
    </label>
    <div>
      <div class="muted small-text" style="margin-bottom:6px">允许的工具范围（不勾选任何组且未填细化 op 时不允许保存）</div>
      <label class="check-chip wide">
        <input type="checkbox" name="allow_all" value="1"{" checked" if allow_all else ""}>
        <b>全部工具 *</b>（一次性允许全部：密钥可调用所有已启用的 MCP 工具）
      </label>
      <div class="check-grid">{"".join(boxes)}</div>
      <input type="text" name="extra_ops" value="{esc(', '.join(extra_ops))}"
             placeholder="细化到 op（可选，逗号分隔，如 cn_codec/base64_encrypt）">
    </div>
    <div class="form-grid">
      <label>最短有效期（秒）
        <input type="number" name="min_ttl_seconds" min="1" value="{int(policy['min_ttl_seconds'])}">
      </label>
      <label>默认有效期（秒）
        <input type="number" name="default_ttl_seconds" min="1" value="{int(policy['default_ttl_seconds'])}">
      </label>
      <label>最长有效期（秒）
        <input type="number" name="max_ttl_seconds" min="1" value="{int(policy['max_ttl_seconds'])}">
      </label>
      <label>默认调用次数
        <input type="number" name="default_max_calls" min="1" value="{int(policy['default_max_calls'])}">
      </label>
      <label>最大调用次数
        <input type="number" name="max_calls" min="1" value="{int(policy['max_calls'])}">
      </label>
      <label>同时有效密钥上限
        <input type="number" name="max_active_keys" min="1" value="{int(policy['max_active_keys'])}">
      </label>
    </div>
    <div class="form-row">
      <button class="btn primary" type="submit">保存策略</button>
    </div>
  </form>
</section>"""


def _guest_keys_section(policy: dict, keys: list[dict],
                        active_count: int = 0) -> str:
    rows = []
    for index, item in enumerate(keys):
        label, badge = _GUEST_STATUS.get(
            str(item.get("status") or ""),
            (str(item.get("status") or "未知"), "risk-write"))
        token = str(item.get("token") or "")
        masked = (token[:6] + "…" + token[-4:]) if len(token) > 12 else "…"
        revoked = bool(item.get("revoked"))
        toggle_text = "恢复" if revoked else "撤销"
        toggle_value = "0" if revoked else "1"
        rows.append(f"""<tr>
  <td class="idx">{index + 1}</td>
  <td>{esc(item.get('name') or '—')}<br><span class="muted small-text">{esc(item.get('id') or '')} · {esc(item.get('created_via') or '')}</span></td>
  <td><code class="token" data-token="{esc(token)}" title="点击复制">{esc(masked)}</code>
      <button class="btn small ghost" type="button" data-copy="{esc(token)}">复制</button></td>
  <td>{_scope_text(item.get('allowed_tools'))}</td>
  <td class="small-text">{esc(fmt_time(item.get('not_before')))}<br>→ {esc(fmt_time(item.get('expires_at')))}</td>
  <td>{int(item.get('used_calls') or 0)} / {int(item.get('max_calls') or 0)}</td>
  <td><span class="badge {badge}">{esc(label)}</span></td>
  <td class="actions">
    <form method="post" action="/keys/guest/revoke" class="inline">
      <input type="hidden" name="key_id" value="{esc(item.get('id') or '')}">
      <input type="hidden" name="revoked" value="{toggle_value}">
      <button class="btn small" type="submit">{toggle_text}</button>
    </form>
    <form method="post" action="/keys/guest/reset" class="inline" data-confirm="确定把该密钥的已用次数清零？">
      <input type="hidden" name="key_id" value="{esc(item.get('id') or '')}">
      <button class="btn small ghost" type="submit">重置次数</button>
    </form>
    <form method="post" action="/keys/guest/delete" class="inline" data-confirm="确定删除这条临时密钥？使用它的客户端将立即无法访问 MCP。">
      <input type="hidden" name="key_id" value="{esc(item.get('id') or '')}">
      <button class="btn small danger" type="submit">删除</button>
    </form>
  </td>
</tr>""")
    if not rows:
        rows.append('<tr><td colspan="8" class="empty">暂无游客 / 临时密钥</td></tr>')
    default_ttl = int(policy["default_ttl_seconds"])
    default_calls = int(policy["default_max_calls"])
    return f"""
<section class="card">
  <h2>游客 / 临时密钥（{len(keys)} 把 · 当前生效 {active_count}）</h2>
  <p class="muted">临时密钥可在管理员约束范围内细化到工具组或具体 op，可设置生效时间、过期时间与调用次数上限。
  每次工具调用只扣减「有效调用」次数（被拒绝的越权调用不扣）。临时密钥的增删改**立即生效**（无需重启 MCP）。</p>
  <div class="table-wrap">
  <table class="table">
    <thead><tr><th style="width:42px">#</th><th>名称 / ID</th><th>密钥</th><th>允许工具</th>
    <th style="width:150px">生效 → 过期</th><th style="width:80px">调用</th><th style="width:86px">状态</th><th style="width:230px">操作</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
  </div>
</section>

<section class="card">
  <h2>管理员签发临时密钥</h2>
  <form method="post" action="/keys/guest/add" class="form">
    <div class="form-grid">
      <label>名称
        <input type="text" name="name" placeholder="如：给小明演示用" maxlength="64">
      </label>
      <label>允许工具（留空或 * = 策略允许的全部；也可写 cn_codec 或 cn_codec/base64_encrypt）
        <input type="text" name="allowed_tools" placeholder="留空 = 继承管理员策略范围" autocomplete="off" spellcheck="false">
      </label>
      <label>有效期（秒，默认 {default_ttl}，最大 {int(policy['max_ttl_seconds'])}）
        <input type="number" name="ttl_seconds" min="1" value="{default_ttl}">
      </label>
      <label>最大调用次数（默认 {default_calls}，最大 {int(policy['max_calls'])}）
        <input type="number" name="max_calls" min="1" value="{default_calls}">
      </label>
      <label>延迟生效（秒，默认 0 = 立即生效）
        <input type="number" name="starts_in_seconds" min="0" value="0">
      </label>
      <label>备注
        <input type="text" name="note" maxlength="200" placeholder="可选">
      </label>
    </div>
    <div class="form-row">
      <button class="btn primary" type="submit">签发临时密钥</button>
    </div>
  </form>
</section>"""


async def keys_page(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    tokens = await run_in_threadpool(read_tokens)
    policy = await run_in_threadpool(guest_mod.read_policy)
    guest_keys = await run_in_threadpool(
        guest_mod.list_guest_keys, include_tokens=True)
    rows = "".join(
        f"""<tr>
  <td class="idx">{i + 1}</td>
  <td><code class="token" data-token="{esc(tok)}">{esc(tok)}</code></td>
  <td class="actions">
    <button class="btn small" data-copy="{esc(tok)}">复制</button>
    <form method="post" action="/keys/delete" class="inline" data-confirm="确定删除这把密钥？使用它的客户端将立即无法访问 MCP。">
      <input type="hidden" name="token" value="{esc(tok)}">
      <button class="btn small danger" type="submit">删除</button>
    </form>
  </td>
</tr>"""
        for i, tok in enumerate(tokens)
    )
    if not rows:
        rows = '<tr><td colspan="3" class="empty">密钥池为空</td></tr>'

    active_count = len([k for k in guest_keys
                        if not k.get("revoked") and k.get("status") != "key_expired"])
    guest_section = _guest_keys_section(policy, guest_keys, active_count)
    policy_section = _guest_policy_form(policy)
    body = f"""
<section class="card">
  <h2>管理员密钥池（{len(tokens)} 把）</h2>
  <p class="muted">管理员固定密钥拥有全部工具的访问权限，长期有效（不限额）。
  MCP HTTP 服务对所有请求校验 <code>Authorization: Bearer &lt;密钥&gt;</code>，命中管理员密钥池或有效的临时密钥即可访问。
  管理员密钥的新增 / 删除由 Web 后台写入配置后自动重启 MCP 生效。</p>
  <table class="table">
    <thead><tr><th style="width:48px">#</th><th>密钥</th><th style="width:170px">操作</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</section>

<section class="card">
  <h2>添加管理员密钥</h2>
  <form method="post" action="/keys/add" class="form-row">
    <input name="token" placeholder="留空则自动生成 32 字节随机密钥" autocomplete="off" spellcheck="false">
    <button class="btn primary" type="submit">添加密钥</button>
  </form>
  <p class="muted small-text">也可以填入自定义字符串（建议至少 16 位随机字符）。至少保留一把管理员密钥，否则 MCP 在非回环地址上会拒绝启动。</p>
</section>

{policy_section}

{guest_section}

<section class="card">
  <h2>使用方式</h2>
  <pre class="code">Authorization: Bearer &lt;密钥&gt;</pre>
  <p class="muted small-text">管理员密钥保存在 <code>mcp_server.auth_tokens</code>；临时密钥保存在
  <code>mcp_server.guest_keys</code>；策略保存在 <code>mcp_server.guest_policy</code>（容器内
  <code>/data/CFergo/config.json</code>）。游客自助申请入口：
  <a href="/guest" target="_blank" rel="noopener">/guest</a>（或直接调用
  <code>POST /__guest/keys</code>、<code>GET /__guest/policy</code>、<code>GET /__guest/me</code>）。</p>
</section>
"""
    return HTMLResponse(layout("API 密钥", "keys", user, body, msg, level))


async def keys_add(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    raw = (form.get("token") or "").strip()
    token = raw or generate_token()

    def mutate(store):
        cfg = store.get("mcp_server", default={}) or {}
        pool = normalize_pool(cfg.get("auth_tokens"))
        if token in pool:
            return False, "该密钥已存在"
        pool.append(token)
        store.setv(pool, "mcp_server", "auth_tokens")
        return True, token

    ok, info = await run_in_threadpool(_update_store, mutate)
    if not ok:
        return redirect("/keys", info, "error")
    await run_in_threadpool(supervisor.restart)
    return redirect("/keys", "已添加密钥并重启 MCP 服务")


async def keys_delete(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    token = (form.get("token") or "").strip()

    def mutate(store):
        cfg = store.get("mcp_server", default={}) or {}
        pool = normalize_pool(cfg.get("auth_tokens"))
        if token not in pool:
            return False, "密钥不存在"
        if len(pool) <= 1:
            return False, "至少保留一把密钥，否则 MCP 在非回环地址上会拒绝启动"
        pool = [t for t in pool if t != token]
        store.setv(pool, "mcp_server", "auth_tokens")
        return True, ""

    ok, info = await run_in_threadpool(_update_store, mutate)
    if not ok:
        return redirect("/keys", info, "error")
    await run_in_threadpool(supervisor.restart)
    return redirect("/keys", "已删除密钥并重启 MCP 服务")


def _form_int(form: dict[str, str], key: str, default: int | None = None) -> int | None:
    raw = (form.get(key) or "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


async def keys_guest_policy(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    multi = await read_form_multi(request)
    form = {key: values[-1] for key, values in multi.items()}
    groups = multi.get("groups", [])
    extra = form.get("extra_ops") or ""
    allow_all = form.get("allow_all") == "1"
    specs = [guest_mod.ALL_TOOLS] if allow_all else (
        list(groups) + guest_mod.split_items(extra))
    patch = {
        "enabled": form.get("enabled") == "1",
        "allowed_tools": specs,
        "min_ttl_seconds": _form_int(form, "min_ttl_seconds"),
        "default_ttl_seconds": _form_int(form, "default_ttl_seconds"),
        "max_ttl_seconds": _form_int(form, "max_ttl_seconds"),
        "default_max_calls": _form_int(form, "default_max_calls"),
        "max_calls": _form_int(form, "max_calls"),
        "max_active_keys": _form_int(form, "max_active_keys"),
    }
    patch = {key: value for key, value in patch.items() if value is not None}
    try:
        await run_in_threadpool(guest_mod.save_policy, patch)
    except guest_mod.GuestKeyError as exc:
        return redirect("/keys", exc.message, "error")
    return redirect("/keys", "游客策略已保存（立即生效，无需重启 MCP）")


async def keys_guest_add(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    body = {
        "name": form.get("name") or "",
        "allowed_tools": form.get("allowed_tools") or None,
        "ttl_seconds": form.get("ttl_seconds") or None,
        "max_calls": form.get("max_calls") or None,
        "starts_in_seconds": form.get("starts_in_seconds") or None,
        "note": form.get("note") or "",
    }
    try:
        result = await run_in_threadpool(
            guest_mod.create_guest_key_request, body, created_via="admin")
    except guest_mod.GuestKeyError as exc:
        return redirect("/keys", exc.message, "error")
    token = result["token"]
    return redirect("/keys", f"已签发临时密钥（{result['key']['id']}），密钥：{token}")


async def keys_guest_revoke(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    key_id = (form.get("key_id") or "").strip()
    revoked = (form.get("revoked") or "1") != "0"
    try:
        await run_in_threadpool(guest_mod.set_guest_key_revoked, key_id, revoked)
    except guest_mod.GuestKeyError as exc:
        return redirect("/keys", exc.message, "error")
    return redirect("/keys", "已撤销该临时密钥" if revoked else "已恢复该临时密钥")


async def keys_guest_delete(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    key_id = (form.get("key_id") or "").strip()
    try:
        await run_in_threadpool(guest_mod.delete_guest_key, key_id)
    except guest_mod.GuestKeyError as exc:
        return redirect("/keys", exc.message, "error")
    return redirect("/keys", "已删除该临时密钥")


async def keys_guest_reset(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    key_id = (form.get("key_id") or "").strip()
    try:
        await run_in_threadpool(guest_mod.reset_guest_key_usage, key_id)
    except guest_mod.GuestKeyError as exc:
        return redirect("/keys", exc.message, "error")
    return redirect("/keys", "已重置该临时密钥的调用次数")


# ---------------------------------------------------------------------------
# 页面：MCP 接口（工具组）
# ---------------------------------------------------------------------------
async def tools_page(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    disabled = await run_in_threadpool(read_disabled_groups)
    cards = []
    for g in GROUPS:
        locked = g.name in ALWAYS_ON_GROUPS
        enabled = locked or g.name not in disabled
        ops_rows = "".join(
            f'<tr><td><code>{esc(op.name)}</code></td>'
            f'<td><span class="badge risk-{esc(op.risk)}">{esc(op.risk)}</span></td>'
            f'<td>{esc(op.summary)}</td></tr>'
            for op in g.ops
        )
        checked = "checked" if enabled else ""
        disabled_attr = "disabled" if locked else ""
        hidden = f'<input type="hidden" name="enabled" value="{esc(g.name)}">' if locked else ""
        lock_note = '<span class="badge">恒启用</span>' if locked else ""
        cards.append(f"""
<div class="tool-card{" off" if not enabled else ""}">
  <div class="tool-head">
    <label class="switch">
      {hidden}
      <input type="checkbox" name="enabled" value="{esc(g.name)}" {checked} {disabled_attr} aria-label="启用工具组 {esc(g.name)}（{esc(g.title)}）">
      <span class="slider"></span>
    </label>
    <div class="tool-title">
      <code class="tool-name">{esc(g.name)}</code>
      <span class="tool-cn">{esc(g.title)}</span>
      {lock_note}
      <span class="badge">{len(g.ops)} ops</span>
      {_risk_badges(g.risks())}
    </div>
  </div>
  <div class="tool-summary">{esc(g.summary)}</div>
  <details>
    <summary>查看 {len(g.ops)} 个 op</summary>
    <table class="table ops">
      <thead><tr><th style="width:200px">op</th><th style="width:90px">风险</th><th>说明</th></tr></thead>
      <tbody>{ops_rows}</tbody>
    </table>
  </details>
</div>""")
    import_err = ""
    if IMPORT_ERRORS:
        import_err = (
            '<div class="flash error">部分工具组导入失败：'
            + esc("；".join(f"{k}: {v}" for k, v in IMPORT_ERRORS.items()))
            + "</div>"
        )
    body = f"""
{import_err}
<section class="card">
  <h2>MCP 工具组（接口）</h2>
  <p class="muted">勾选 = 注册该工具组（MCP 工具）；取消勾选 = 禁用。保存后 MCP 服务自动重启使配置生效。<code>cn_help</code> 是发现与契约入口，固定启用。</p>
  <form method="post" action="/tools/save">
    <div class="tool-list">{"".join(cards)}</div>
    <div class="save-bar">
      <button class="btn primary" type="submit">保存并重启 MCP</button>
      <span class="muted small-text">修改写入 <code>mcp_server.disabled_groups</code></span>
    </div>
  </form>
</section>
"""
    return HTMLResponse(layout("MCP 接口", "tools", user, body, msg, level))


async def tools_save(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form_multi(request)
    enabled = set(form.get("enabled", []))
    disabled = sorted(
        g.name for g in GROUPS if g.name not in enabled and g.name not in ALWAYS_ON_GROUPS
    )

    def mutate(store):
        store.setv(disabled, "mcp_server", "disabled_groups")
        return disabled

    await run_in_threadpool(_update_store, mutate)
    await run_in_threadpool(supervisor.restart)
    if disabled:
        return redirect("/tools", f"已保存：禁用 {len(disabled)} 个工具组，MCP 已重启")
    return redirect("/tools", "已保存：全部工具组启用，MCP 已重启")


# ---------------------------------------------------------------------------
# 账号：自定义头像 / 修改密码（均通过点击头像弹出的居中表单提交）
# ---------------------------------------------------------------------------
async def profile_avatar(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    nxt = _safe_next(form.get("next"))
    if (form.get("reset") or "") == "1":
        await run_in_threadpool(
            _update_store, lambda store: store.setv("", "webui", "avatar")
        )
        log_line(f"管理员 {user} 已恢复默认头像")
        return redirect(nxt, "已恢复默认头像")
    data = (form.get("avatar") or "").strip()
    if not _valid_avatar(data):
        return redirect(
            nxt, "头像无效：仅支持 PNG / JPG / WebP / GIF，且不超过 512 KB", "error"
        )
    await run_in_threadpool(
        _update_store, lambda store: store.setv(data, "webui", "avatar")
    )
    log_line(f"管理员 {user} 已更新自定义头像")
    return redirect(nxt, "头像已更新")


async def security_password(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    nxt = _safe_next(form.get("next"))
    current = form.get("current") or ""
    new_password = form.get("new_password") or ""
    confirm = form.get("confirm") or ""

    if len(new_password) < MIN_PASSWORD_LEN:
        return redirect(nxt, f"新密码至少 {MIN_PASSWORD_LEN} 位", "error")
    if new_password != confirm:
        return redirect(nxt, "两次输入的新密码不一致", "error")
    if new_password == current:
        return redirect(nxt, "新密码不能与当前密码相同", "error")

    def mutate(store):
        if not _verify_password(store, current):
            return False
        _set_password(store, new_password)
        return True

    ok = await run_in_threadpool(_update_store, mutate)
    if not ok:
        return redirect(nxt, "当前密码不正确", "error")
    clear_sessions()
    log_line(f"管理员 {user} 已修改 Web 管理后台密码，全部会话已失效")
    resp = redirect("/login", "密码已修改，请使用新密码重新登录")
    resp.delete_cookie(SESSION_COOKIE, path="/")
    resp.delete_cookie(REMEMBER_COOKIE, path="/")
    return resp


# ---------------------------------------------------------------------------
# 页面：MCP 调用轨迹（对接 MCP 的 /__traces 只读端点）
# ---------------------------------------------------------------------------
def _short(text: str, limit: int = 28) -> str:
    value = str(text or "")
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


async def traces_page(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    qp = request.query_params
    session_id = (qp.get("session_id") or "").strip()
    tool = (qp.get("tool") or "").strip()
    op = (qp.get("op") or "").strip()
    ok_filter = (qp.get("ok") or "").strip().lower()
    if ok_filter not in ("true", "false"):
        ok_filter = ""
    try:
        limit = int(qp.get("limit") or 100)
    except ValueError:
        limit = 100
    limit = max(1, min(limit, 500))
    with_params = (qp.get("with_params") or "1").lower() not in ("0", "false", "no", "off")
    auto = (qp.get("auto") or "").lower() in ("1", "true", "on")
    query = {
        "limit": str(limit),
        "with_params": "1" if with_params else "0",
    }
    for key, val in (("session_id", session_id), ("tool", tool), ("op", op), ("ok", ok_filter)):
        if val:
            query[key] = val
    data = await run_in_threadpool(fetch_mcp_traces, query)

    if data is None:
        trace_body = (
            '<div class="flash error">暂时无法获取调用轨迹：MCP 服务未就绪，'
            "或当前镜像的 MCP 尚未提供 <code>/__traces</code> 端点。</div>"
        )
        summary_html = ""
    else:
        traces = data.get("traces") or []
        callers = data.get("callers") or []
        total = data.get("total", len(traces))
        latest_seq = data.get("latest_seq", 0)
        transport = data.get("transport", "—")
        summary_html = f"""
<div class="grid stats">
  <div class="card stat">
    <div class="stat-label">匹配轨迹</div>
    <div class="stat-value">{esc(total)}</div>
    <div class="stat-sub">当前页 {esc(len(traces))} 条 · 上限 2000 条（进程内）</div>
  </div>
  <div class="card stat">
    <div class="stat-label">调用者</div>
    <div class="stat-value">{esc(len(callers))}</div>
    <div class="stat-sub">按 session / 客户端聚合</div>
  </div>
  <div class="card stat">
    <div class="stat-label">最新序号</div>
    <div class="stat-value">{esc(latest_seq)}</div>
    <div class="stat-sub">增量拉取用 since_seq</div>
  </div>
  <div class="card stat">
    <div class="stat-label">传输方式</div>
    <div class="stat-value" style="font-size:1.25rem">{esc(transport)}</div>
    <div class="stat-sub">MCP 服务进程内采集</div>
  </div>
</div>
"""

        caller_rows = "".join(
            f"""<tr>
  <td><code title="{esc(c.get('caller_id', ''))}">{esc(_short(c.get('caller_id', ''), 24))}</code></td>
  <td>{esc(c.get('transport', '') or '—')}</td>
  <td>{esc(c.get('client_name', '') or '—')}{' ' + esc(c.get('client_version', '')) if c.get('client_version') else ''}</td>
  <td title="{esc(c.get('client', ''))}">{esc(_short(c.get('client', '') or '—', 22))}</td>
  <td title="{esc(c.get('user_agent', ''))}">{esc(_short(c.get('user_agent', '') or '—', 30))}</td>
  <td>{esc(c.get('call_count', 0))} <span class="muted">/ {esc(c.get('ok_count', 0))} / {esc(c.get('error_count', 0))}</span></td>
  <td>{esc(c.get('last_time', '') or '—')}</td>
</tr>"""
            for c in callers
        )
        if not caller_rows:
            caller_rows = '<tr><td colspan="7" class="empty">暂无调用者记录</td></tr>'

        trace_rows = []
        for t in traces:
            ok = bool(t.get("ok"))
            badge = (
                '<span class="badge risk-read">成功</span>'
                if ok
                else f'<span class="badge risk-intrusive">失败{(" · " + esc(t.get("error_code"))) if t.get("error_code") else ""}</span>'
            )
            params_html = ""
            if with_params:
                try:
                    pretty = json.dumps(t.get("params") or {}, ensure_ascii=False, indent=2)
                except (TypeError, ValueError):
                    pretty = str(t.get("params") or "")
                params_html = (
                    f'<details><summary>参数</summary><pre class="code">{esc(pretty)}</pre></details>'
                )
            caller = t.get("caller") or {}
            trace_rows.append(
                f"""<tr>
  <td class="idx">{esc(t.get('seq', ''))}</td>
  <td>{esc(t.get('time', '') or '—')}</td>
  <td><code title="{esc(t.get('caller_id', ''))}">{esc(_short(t.get('caller_id', ''), 18))}</code></td>
  <td><code>{esc(t.get('tool', ''))}</code></td>
  <td><code>{esc(t.get('op', ''))}</code></td>
  <td>{badge}</td>
  <td>{esc(t.get('elapsed_ms', 0))} ms</td>
  <td>{params_html or '<span class="muted">—</span>'}</td>
</tr>"""
            )
        trace_table = "".join(trace_rows) or '<tr><td colspan="8" class="empty">暂无调用轨迹</td></tr>'
        trace_body = f"""
<section class="card">
  <h2>调用者汇总（{len(callers)}）</h2>
  <p class="muted small-text">按调用者（MCP session_id / 客户端名）聚合：调用次数 / 成功 / 失败。</p>
  <div class="table-wrap">
    <table class="table traces">
      <thead><tr><th>调用者</th><th>传输</th><th>客户端</th><th>来源</th><th>User-Agent</th><th>调用 / 成功 / 失败</th><th>最近调用</th></tr></thead>
      <tbody>{caller_rows}</tbody>
    </table>
  </div>
</section>
<section class="card">
  <h2>调用明细（{len(traces)} 条）</h2>
  <div class="table-wrap">
    <table class="table traces">
      <thead><tr><th style="width:56px">#</th><th style="width:150px">时间</th><th>调用者</th><th>工具</th><th>op</th><th style="width:90px">结果</th><th style="width:86px">耗时</th><th>参数</th></tr></thead>
      <tbody>{trace_table}</tbody>
    </table>
  </div>
</section>
"""

    ok_selected = ok_filter
    def _sel(value: str) -> str:
        return "selected" if ok_selected == value else ""

    filter_form = f"""
<section class="card">
  <h2>筛选</h2>
  <form method="get" action="/traces" class="trace-filters">
    <label>调用者 session_id<input type="text" name="session_id" value="{esc(session_id)}" placeholder="mcp-session-id" autocomplete="off"></label>
    <label>工具<input type="text" name="tool" value="{esc(tool)}" placeholder="如 cn_help" autocomplete="off"></label>
    <label>op<input type="text" name="op" value="{esc(op)}" placeholder="如 traces" autocomplete="off"></label>
    <label>结果
      <select name="ok">
        <option value="" {_sel('')}>全部</option>
        <option value="true" {_sel('true')}>成功</option>
        <option value="false" {_sel('false')}>失败</option>
      </select>
    </label>
    <label>条数
      <select name="limit">
        {''.join(f'<option value="{n}" {"selected" if n == limit else ""}>{n}</option>' for n in (50, 100, 200, 500))}
      </select>
    </label>
    <label class="trace-check"><input type="checkbox" name="with_params" value="1" {'checked' if with_params else ''}> 显示参数</label>
    <label class="trace-check"><input type="checkbox" name="auto" value="1" {'checked' if auto else ''}> 每 5 秒自动刷新</label>
    <button class="btn primary" type="submit">应用筛选</button>
    <a class="btn" href="/traces">重置</a>
  </form>
  <p class="muted small-text">数据来自 MCP 服务进程内的 <code>call_tracker</code>：只保留最近 2000 条调用，容器重启后清空；参数已脱敏并裁剪。也可通过 <code>cn_help(op="traces")</code> 或 <code>GET /__traces</code> 查询。</p>
</section>
"""
    body = f"""{summary_html}
{filter_form}
{trace_body}
"""
    return HTMLResponse(
        layout("调用轨迹", "traces", user, body, msg, level, auto_refresh=5 if auto else 0)
    )


# ---------------------------------------------------------------------------
# 健康检查 / 状态 API
# ---------------------------------------------------------------------------
async def healthz(request: Request) -> Response:
    st = supervisor.status()
    payload = {"ok": bool(st["ready"]), "mcp": st}
    return JSONResponse(payload, status_code=200 if st["ready"] else 503)


async def api_status(request: Request) -> Response:
    user = session_user(request)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    st = supervisor.status()
    return JSONResponse(
        {
            "ok": st["ready"],
            "mcp": st,
            "tokens": len(read_tokens()),
            "disabled_groups": sorted(read_disabled_groups()),
            "mcp_port": MCP_PORT,
        }
    )


async def api_traces(request: Request) -> Response:
    """JSON 形式返回 MCP 调用轨迹（需登录），供前端轮询 / 外部脚本使用。"""
    user = session_user(request)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    qp = request.query_params
    query = {
        key: qp.get(key)
        for key in ("session_id", "tool", "op", "ok", "limit", "since_seq", "offset", "with_params")
        if qp.get(key) not in (None, "")
    }
    data = await run_in_threadpool(fetch_mcp_traces, query)
    if data is None:
        return JSONResponse({"error": "traces_unavailable"}, status_code=502)
    return JSONResponse(data)


async def security_page_removed(request: Request) -> Response:
    """旧的侧边「修改密码」页面已移除：入口统一为点击头像弹出的账号弹窗。"""
    return redirect("/")


# ---------------------------------------------------------------------------
# 游客自助：申请临时密钥（公开页面 + 公共 JSON API）
# ---------------------------------------------------------------------------
def _guest_page_html(request: Request, policy: dict, *,
                     form: dict[str, str] | None = None,
                     created: dict | None = None,
                     error: str = "") -> str:
    host = _public_host(request)
    form = form or {}
    flash = _flash(error, "error") if error else ""
    mcp_url = f"http://{host}:{MCP_PORT}/mcp"
    allowed = list(policy["allowed_tools"])
    allow_all_policy = guest_mod.ALL_TOOLS in allowed
    selectable = [g.name for g in GROUPS] if allow_all_policy else [
        spec for spec in allowed if "/" not in spec]
    extra_policy_ops = [spec for spec in allowed if "/" in spec]
    selected_groups = set(form.get("groups") or [])
    if isinstance(form.get("groups"), str):
        selected_groups = {form["groups"]}
    boxes = "".join(
        f'<label class="check-chip"><input type="checkbox" name="groups" '
        f'value="{esc(name)}"'
        f'{" checked" if name in selected_groups else ""}>{esc(name)}</label>'
        for name in selectable
    )
    extra_value = form.get("extra_ops") or ""
    default_ttl = int(policy["default_ttl_seconds"])
    default_calls = int(policy["default_max_calls"])
    scope_text = ("全部工具（管理员允许的全部）" if allow_all_policy
                  else ", ".join(allowed))
    summary = f"""
  <div class="kv"><span>服务地址</span><code>{esc(mcp_url)}</code></div>
  <div class="kv"><span>允许的工具</span><code>{esc(scope_text)}</code></div>
  <div class="kv"><span>有效期范围</span><b>{int(policy['min_ttl_seconds'])}–{int(policy['max_ttl_seconds'])} 秒（默认 {default_ttl} 秒）</b></div>
  <div class="kv"><span>调用次数</span><b>1–{int(policy['max_calls'])} 次（默认 {default_calls} 次）</b></div>
  <div class="kv"><span>当前有效密钥</span><b>{guest_mod.active_key_count()} / {int(policy['max_active_keys'])}</b></div>
"""
    if created:
        token = str(created.get("token") or "")
        key = created.get("key") or {}
        scope = key.get("allowed_tools") or []
        result_html = f"""
<section class="card">
  <h2>密钥已签发</h2>
  <p class="muted">密钥明文仅在此刻返回一次，请立即保存；遗失后只能重新申请。</p>
  <div class="form-row">
    <code class="token" data-token="{esc(token)}">{esc(token)}</code>
    <button class="btn small" type="button" data-copy="{esc(token)}">复制</button>
  </div>
  <div class="kv"><span>密钥 ID</span><code>{esc(key.get('id') or '')}</code></div>
  <div class="kv"><span>允许工具</span>{_scope_text(scope)}</div>
  <div class="kv"><span>生效时间</span><b>{esc(fmt_time(key.get('not_before')))}</b></div>
  <div class="kv"><span>过期时间</span><b>{esc(fmt_time(key.get('expires_at')))}</b></div>
  <div class="kv"><span>调用次数</span><b>0 / {int(key.get('max_calls') or 0)}</b></div>
  <h3>调用方式</h3>
  <pre class="code">Authorization: Bearer {esc(token)}</pre>
  <p class="muted small-text">MCP 端点：<code>{esc(mcp_url)}</code>；查询剩余次数 / 过期时间：
  <code>GET http://{esc(host)}:{MCP_PORT}/__guest/me</code>（携带同一 Authorization 头）。</p>
  <p><a class="btn primary" href="/guest">再申请一把</a></p>
</section>"""
    elif not policy["enabled"]:
        result_html = """
<section class="card">
  <h2>暂未开放</h2>
  <p class="muted">管理员当前未开放游客自助生成密钥。请联系管理员，或使用管理员签发的密钥。</p>
</section>"""
    else:
        result_html = f"""
<section class="card">
  <h2>申请临时密钥</h2>
  <form method="post" action="/guest/create" class="form">
    <label>名称（可选）
      <input type="text" name="name" maxlength="64" placeholder="方便自己区分用途"
             value="{esc(form.get('name') or '')}">
    </label>
    <div>
      <div class="muted small-text" style="margin-bottom:6px">
        允许的工具（只勾选你需要的；<b>不勾选 = 继承管理员允许的全部</b>；超出管理员范围会被拒绝）
      </div>
      <label class="check-chip wide">
        <input type="checkbox" name="allow_all" value="1">
        全部（管理员允许范围内）
      </label>
      <div class="check-grid">{boxes}</div>
      <input type="text" name="extra_ops" value="{esc(extra_value)}"
             placeholder="细化到 op（可选，逗号分隔，如 cn_codec/base64_encrypt）"
             autocomplete="off" spellcheck="false">
    </div>
    <div class="form-grid">
      <label>有效期（秒，{int(policy['min_ttl_seconds'])}–{int(policy['max_ttl_seconds'])}）
        <input type="number" name="ttl_seconds" min="{int(policy['min_ttl_seconds'])}"
               max="{int(policy['max_ttl_seconds'])}"
               value="{esc(form.get('ttl_seconds') or str(default_ttl))}">
      </label>
      <label>最大调用次数（1–{int(policy['max_calls'])}）
        <input type="number" name="max_calls" min="1" max="{int(policy['max_calls'])}"
               value="{esc(form.get('max_calls') or str(default_calls))}">
      </label>
      <label>延迟生效（秒，0 = 立即）
        <input type="number" name="starts_in_seconds" min="0"
               value="{esc(form.get('starts_in_seconds') or '0')}">
      </label>
    </div>
    <div class="form-row">
      <button class="btn primary" type="submit">生成我的临时密钥</button>
    </div>
  </form>
  <p class="muted small-text">也可以用 JSON API：<code>POST /api/guest/keys</code>（或 MCP 端口
  <code>POST /__guest/keys</code>），字段：name / allowed_tools / ttl_seconds /
  starts_in_seconds / max_calls。策略与剩余名额见 <code>GET /api/guest/policy</code>。</p>
</section>"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>申请临时密钥 · CFergo MCP</title>
<link rel="stylesheet" href="/static/admin.css">
</head>
<body class="login-body guest-body">
<div class="guest-wrap">
  <div class="login-card guest-card">
    <div class="login-logo">C</div>
    <h1>申请临时 MCP 密钥</h1>
    <p class="muted">CFergo MCP 服务 · 游客 / 临时密钥自助申请</p>
    {flash}
    {result_html}
    <section class="card">
      <h2>当前管理员约束</h2>
      {summary}
    </section>
  </div>
</div>
<script src="/static/admin.js"></script>
</body>
</html>"""


async def guest_page(request: Request) -> Response:
    policy = await run_in_threadpool(guest_mod.read_policy)
    return HTMLResponse(_guest_page_html(request, policy))


async def guest_create(request: Request) -> Response:
    policy = await run_in_threadpool(guest_mod.read_policy)
    multi = await read_form_multi(request)
    form = {key: values[-1] for key, values in multi.items()}
    groups = multi.get("groups", [])
    allow_all = form.get("allow_all") == "1"
    extra = form.get("extra_ops") or ""
    specs = [guest_mod.ALL_TOOLS] if allow_all else (
        list(groups) + guest_mod.split_items(extra))
    body = {
        "name": form.get("name") or "",
        "allowed_tools": specs or None,
        "ttl_seconds": form.get("ttl_seconds") or None,
        "max_calls": form.get("max_calls") or None,
        "starts_in_seconds": form.get("starts_in_seconds") or None,
    }
    status, payload = await run_in_threadpool(guest_mod.handle_guest_create, body)
    if status == 201:
        return HTMLResponse(_guest_page_html(request, policy, created=payload))
    return HTMLResponse(
        _guest_page_html(request, policy, form=form,
                         error=str(payload.get("message") or "申请失败")),
        status_code=status)


async def api_guest_policy(request: Request) -> Response:
    payload = await run_in_threadpool(guest_mod.public_policy_payload)
    return JSONResponse(payload)


async def api_guest_keys(request: Request) -> Response:
    body: object = {}
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - 兼容表单提交
        try:
            body = await read_form(request)
        except Exception:  # noqa: BLE001
            body = {}
    status, payload = await run_in_threadpool(
        guest_mod.handle_guest_create, body if isinstance(body, dict) else {})
    return JSONResponse(payload, status_code=status)


async def api_guest_me(request: Request) -> Response:
    auth = request.headers.get("authorization", "") or ""
    parts = auth.split(None, 1)
    token = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else ""
    status, payload = await run_in_threadpool(guest_mod.handle_guest_me, token)
    return JSONResponse(payload, status_code=status)


# ---------------------------------------------------------------------------
# 中间件：安全响应头 + POST 来源校验
# ---------------------------------------------------------------------------
def _hostname_of(value: str) -> str:
    """从 Origin / Host 值中提取小写主机名（忽略协议与端口）。"""
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "//" + text
    try:
        return (urlsplit(text).hostname or "").lower()
    except ValueError:
        return ""


def _allowed_hostnames(request: Request) -> set[str]:
    """本请求可接受的主机名：Host / X-Forwarded-Host / Forwarded。"""
    hosts: set[str] = set()
    for header in ("host", "x-forwarded-host"):
        raw = request.headers.get(header, "")
        for part in raw.split(","):
            name = _hostname_of(part)
            if name:
                hosts.add(name)
    forwarded = request.headers.get("forwarded", "")
    for part in forwarded.split(","):
        for item in part.split(";"):
            item = item.strip()
            if item.lower().startswith("host="):
                name = _hostname_of(item[5:].strip('"'))
                if name:
                    hosts.add(name)
    return hosts


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("origin")
            allowed = _allowed_hostnames(request)
            origin_host = ""
            if origin and origin.strip().lower() != "null":
                origin_host = _hostname_of(origin)
            sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            # 浏览器对 POST 会带 Origin；优先比较主机名（忽略协议 / 端口），
            # 兼容反向代理改写 Host 的场景。若浏览器明确标记为同源
            # （Sec-Fetch-Site: same-origin / same-site / none），即使代理改写了
            # Host 也放行；跨站请求仍受 SameSite=Lax 会话 Cookie 约束。
            same_site_hint = sec_fetch_site in ("same-origin", "same-site", "none")
            # Origin 为 "null" / 缺失（内嵌页面、隐私浏览器、部分 WebView）时
            # 无法判断来源，直接放行；登录后状态变更请求仍受 SameSite=Lax
            # 会话 Cookie 约束。只有明确给出其他主机名且不匹配时才拒绝。
            origin_ok = (not origin_host) or origin_host in allowed or same_site_hint
            if origin and not origin_ok:
                log_line(
                    f"拒绝跨站请求：path={request.url.path} origin={origin!r} "
                    f"host={request.headers.get('host', '')!r} "
                    f"x-forwarded-host={request.headers.get('x-forwarded-host', '')!r} "
                    f"sec-fetch-site={sec_fetch_site!r}"
                )
                return PlainTextResponse("跨站请求被拒绝", status_code=403)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


# ---------------------------------------------------------------------------
# 生命周期 / 应用
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app):
    bootstrap_config()
    log_line(f"Web 管理后台监听 http://{UI_HOST}:{UI_PORT}/")
    await run_in_threadpool(supervisor.start)
    try:
        yield
    finally:
        await run_in_threadpool(supervisor.stop)


routes = [
    Route("/", dashboard, methods=["GET"]),
    Route("/login", login_get, methods=["GET"]),
    Route("/login", login_post, methods=["POST"]),
    Route("/logout", logout_post, methods=["POST"]),
    Route("/keys", keys_page, methods=["GET"]),
    Route("/keys/add", keys_add, methods=["POST"]),
    Route("/keys/delete", keys_delete, methods=["POST"]),
    Route("/keys/guest-policy", keys_guest_policy, methods=["POST"]),
    Route("/keys/guest/add", keys_guest_add, methods=["POST"]),
    Route("/keys/guest/revoke", keys_guest_revoke, methods=["POST"]),
    Route("/keys/guest/delete", keys_guest_delete, methods=["POST"]),
    Route("/keys/guest/reset", keys_guest_reset, methods=["POST"]),
    Route("/guest", guest_page, methods=["GET"]),
    Route("/guest/create", guest_create, methods=["POST"]),
    Route("/api/guest/policy", api_guest_policy, methods=["GET"]),
    Route("/api/guest/keys", api_guest_keys, methods=["POST"]),
    Route("/api/guest/me", api_guest_me, methods=["GET"]),
    Route("/tools", tools_page, methods=["GET"]),
    Route("/tools/save", tools_save, methods=["POST"]),
    Route("/traces", traces_page, methods=["GET"]),
    Route("/profile/avatar", profile_avatar, methods=["POST"]),
    Route("/security/password", security_password, methods=["POST"]),
    Route("/security", security_page_removed, methods=["GET"]),
    Route("/mcp/restart", mcp_restart, methods=["POST"]),
    Route("/healthz", healthz, methods=["GET"]),
    Route("/api/status", api_status, methods=["GET"]),
    Route("/api/traces", api_traces, methods=["GET"]),
    Mount("/static", app=StaticFiles(directory=str(WEBUI_DIR / "static")), name="static"),
]

app = Starlette(
    routes=routes,
    lifespan=lifespan,
    middleware=[Middleware(SecurityMiddleware)],
)


def _handle_signal(signum, frame):  # noqa: ANN001
    log_line(f"收到信号 {signum}，准备退出")
    supervisor.stop()
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, _handle_signal)
    uvicorn.run(app, host=UI_HOST, port=UI_PORT, log_level="info", access_log=True)
