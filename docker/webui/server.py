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

import hashlib
import hmac
import html
import json
import os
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
PBKDF2_ITERATIONS = 600_000
MIN_PASSWORD_LEN = 8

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


def create_session(user: str) -> str:
    token = secrets.token_urlsafe(32)
    with _sessions_lock:
        _sessions[token] = {"user": user, "expires": time.time() + SESSION_TTL}
    return token


def session_user(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    with _sessions_lock:
        info = _sessions.get(token)
        if not info:
            return None
        if info["expires"] < time.time():
            _sessions.pop(token, None)
            return None
        return info["user"]


def drop_session(request: Request) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        with _sessions_lock:
            _sessions.pop(token, None)


def clear_sessions() -> None:
    with _sessions_lock:
        _sessions.clear()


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
            log_line("             登录后请在「修改密码」页修改。")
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
    ("/security", "修改密码", "security"),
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
    "security": (
        '<rect x="5" y="10.5" width="14" height="10" rx="2.5"/>'
        '<path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>'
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


def layout(title: str, active: str, user: str, body: str, msg: str | None = None,
           level: str = "ok") -> str:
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
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{esc(title)} · CFergo MCP 管理后台</title>
<link rel="stylesheet" href="/static/admin.css">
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
      <div class="user-chip"><span class="avatar">{esc(user[:1].upper())}</span>{esc(user)}</div>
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
          <span class="avatar" aria-hidden="true">{esc(user[:1].upper())}</span>
          <form method="post" action="/logout"><button class="btn ghost small" type="submit">退出登录</button></form>
        </span>
        <span class="ver-pill">v{esc(MCP_VERSION)}</span>
      </div>
    </header>
    {flash}
    {body}
  </main>
</div>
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
      <button class="btn primary block" type="submit">登录</button>
    </form>
    <p class="login-hint">初始密码已打印在容器日志中：<code>docker logs &lt;容器名&gt;</code></p>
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
    nxt = form.get("next") or "/"
    if not nxt.startswith("/") or nxt.startswith("//"):
        nxt = "/"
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
    return resp


async def logout_post(request: Request) -> Response:
    drop_session(request)
    resp = redirect("/login", "已退出登录")
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


# ---------------------------------------------------------------------------
# 通用请求辅助
# ---------------------------------------------------------------------------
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
  <p class="muted">密钥在 <a href="/keys">API 密钥</a> 页管理；工具组在 <a href="/tools">MCP 接口</a> 页启停。</p>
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
# 页面：API 密钥
# ---------------------------------------------------------------------------
async def keys_page(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    tokens = await run_in_threadpool(read_tokens)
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

    body = f"""
<section class="card">
  <h2>密钥池（{len(tokens)} 把）</h2>
  <p class="muted">MCP HTTP 服务对所有请求校验 <code>Authorization: Bearer &lt;密钥&gt;</code>，命中池中任意一把即可访问。新增或删除后 MCP 服务会自动重启生效。</p>
  <table class="table">
    <thead><tr><th style="width:48px">#</th><th>密钥</th><th style="width:170px">操作</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
</section>

<section class="card">
  <h2>添加密钥</h2>
  <form method="post" action="/keys/add" class="form-row">
    <input name="token" placeholder="留空则自动生成 32 字节随机密钥" autocomplete="off" spellcheck="false">
    <button class="btn primary" type="submit">添加密钥</button>
  </form>
  <p class="muted small-text">也可以填入自定义字符串（建议至少 16 位随机字符）。至少保留一把密钥，否则 MCP 在非回环地址上会拒绝启动。</p>
</section>

<section class="card">
  <h2>使用方式</h2>
  <pre class="code">Authorization: Bearer &lt;密钥&gt;</pre>
  <p class="muted small-text">密钥以明文保存在容器持久化目录 <code>/data/CFergo/config.json</code> 的 <code>mcp_server.auth_tokens</code> 中。</p>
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
# 页面：修改密码
# ---------------------------------------------------------------------------
async def security_page(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    msg, level = get_msg(request)
    body = f"""
<section class="card narrow">
  <h2>修改管理员密码</h2>
  <p class="muted">当前登录用户：<b>{esc(user)}</b>。修改成功后全部会话失效，需要使用新密码重新登录。</p>
  <form method="post" action="/security/password" class="form">
    <label>当前密码<input type="password" name="current" autocomplete="current-password" required></label>
    <label>新密码（至少 {MIN_PASSWORD_LEN} 位）<input type="password" name="new_password" autocomplete="new-password" minlength="{MIN_PASSWORD_LEN}" required></label>
    <label>确认新密码<input type="password" name="confirm" autocomplete="new-password" minlength="{MIN_PASSWORD_LEN}" required></label>
    <button class="btn primary" type="submit">修改密码</button>
  </form>
</section>
<section class="card narrow">
  <h2>安全说明</h2>
  <ul class="muted small-text">
    <li>密码使用 PBKDF2-SHA256（{PBKDF2_ITERATIONS} 次迭代 + 随机盐）存储，不保存明文。</li>
    <li>初始密码只在首次启动时输出到容器日志，可通过 <code>docker logs &lt;容器名&gt;</code> 查看。</li>
    <li>也可通过环境变量 <code>CFERGO_UI_PASSWORD</code> 指定密码（每次启动都会按该值重置）。</li>
    <li>登录会话保存在服务端内存中，有效期 12 小时，Cookie 为 HttpOnly + SameSite=Lax。</li>
  </ul>
</section>
"""
    return HTMLResponse(layout("修改密码", "security", user, body, msg, level))


async def security_password(request: Request) -> Response:
    user = require_user(request)
    if isinstance(user, RedirectResponse):
        return user
    form = await read_form(request)
    current = form.get("current") or ""
    new_password = form.get("new_password") or ""
    confirm = form.get("confirm") or ""

    if len(new_password) < MIN_PASSWORD_LEN:
        return redirect("/security", f"新密码至少 {MIN_PASSWORD_LEN} 位", "error")
    if new_password != confirm:
        return redirect("/security", "两次输入的新密码不一致", "error")
    if new_password == current:
        return redirect("/security", "新密码不能与当前密码相同", "error")

    def mutate(store):
        if not _verify_password(store, current):
            return False
        _set_password(store, new_password)
        return True

    ok = await run_in_threadpool(_update_store, mutate)
    if not ok:
        return redirect("/security", "当前密码不正确", "error")
    clear_sessions()
    log_line(f"管理员 {user} 已修改 Web 管理后台密码，全部会话已失效")
    return redirect("/login", "密码已修改，请使用新密码重新登录")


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
    Route("/tools", tools_page, methods=["GET"]),
    Route("/tools/save", tools_save, methods=["POST"]),
    Route("/security", security_page, methods=["GET"]),
    Route("/security/password", security_password, methods=["POST"]),
    Route("/mcp/restart", mcp_restart, methods=["POST"]),
    Route("/healthz", healthz, methods=["GET"]),
    Route("/api/status", api_status, methods=["GET"]),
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
