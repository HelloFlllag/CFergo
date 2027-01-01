# -*- coding: utf-8 -*-
"""MCP HTTP 服务的进程管理与状态检测（纯逻辑，不依赖 UI）。

CFergo 的 MCP 服务器 ``mcp/server.py`` 支持 stdio 与 streamable-http 两种
传输。stdio 模式由宿主（Claude Desktop / Cursor 等）以子进程方式拉起，GUI
无法也不应接管；本模块管理的是 **HTTP 长驻服务进程**：

- 用 ``subprocess.Popen`` 拉起 MCP 服务子进程（dev 为
  ``python mcp/server.py --http ...``；打包后为同目录的
  ``CFergoMcp.exe --http ...``）；
- 提供优雅停止（先 terminate，超时再 kill）；
- 通过探测 ``host:port`` 是否监听判断「运行中」状态（与是否由本 GUI 启动无关，
  因此也能识别外部手动启动的服务）。

本模块不导入任何 UI 模块，进程输出以回调形式暴露给界面层。
"""

from __future__ import annotations

import atexit
import ipaddress
import json
import os
import socket
import subprocess
import sys
import weakref
from pathlib import Path
from urllib.parse import quote, urlencode
from typing import Any, Callable

#: 默认监听地址与端口（与 mcp/start_http.cmd 保持一致）
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000

#: 启动后等待服务就绪的最长时间（秒）
_READY_TIMEOUT = 10.0

#: 停止进程的优雅等待（秒），超时后强制 kill
_TERM_GRACE = 3.0


def project_root() -> Path:
    """项目根目录（源码运行时为 ``mcp/`` 的上级，打包后为 exe 目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def server_script() -> Path:
    """MCP 服务器入口脚本路径：``<root>/mcp/server.py``（仅 dev 模式使用）。"""
    return project_root() / "mcp" / "server.py"


#: 打包后随主程序一起分发的 MCP 服务子进程名
MCP_WORKER_EXE = "CFergoMcp.exe"


def _launch_head() -> list[str]:
    """拼出 MCP 服务启动命令的前半段（后半段为 ``--http --host --port``）。

    - dev：``python mcp/server.py``；
    - 冻结：``CFergoMcp.exe``（同目录专用子程序）。冻结态不能再用
      ``sys.executable + server.py`` —— exe 会把所有参数当 GUI 启动，
      导致再开一个实例抢 QtWebEngine 缓存、MCP 服务永远起不来。
    """
    if getattr(sys, "frozen", False):
        worker = Path(sys.executable).resolve().parent / MCP_WORKER_EXE
        if worker.is_file():
            return [str(worker)]
        # 老版本包没带 MCP 子程序：返回占位（start() 里给出友好错误）
        return ["__missing_worker__"]
    return [sys.executable or "python", str(server_script())]


def config_path() -> Path:
    """宿主连接配置文件路径：``<root>/mcp/mcp.json``。

    这是给 Claude Desktop / Cursor 等宿主配置 stdio 连接用的 mcpServers 片段，
    与 HTTP 服务的 host/port 配置（store 的 ``mcp_server`` 节）相互独立。
    """
    return project_root() / "mcp" / "mcp.json"


def read_config() -> str:
    """读取 mcp.json 文本；文件不存在时返回当前环境的默认宿主配置。"""
    path = config_path()
    if not path.is_file():
        return default_host_config_text()
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return default_host_config_text()


def default_host_config_text() -> str:
    """生成当前运行环境可用的 MCP 宿主（stdio）配置片段。"""
    if getattr(sys, "frozen", False):
        command = str(Path(sys.executable).resolve().parent / MCP_WORKER_EXE)
        args: list[str] = []
    else:
        command = sys.executable or "python"
        args = [str(server_script())]
    payload = {
        "mcpServers": {
            "CFergo": {
                "command": command,
                "args": args,
                "env": {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
            }
        }
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def write_config(text: str) -> None:
    """把文本写回 mcp.json（父目录不存在时先创建）。"""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def validate_config(text: str) -> str | None:
    """校验 mcp.json 文本是否为合法 JSON；合法返回 None，否则返回错误信息。"""
    import json
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        return f"JSON 解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}"
    except Exception as exc:  # noqa: BLE001
        return f"校验失败：{exc}"
    return None


def port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    """探测 ``host:port`` 是否有进程在监听（TCP connect）。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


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


def preflight(host: str, port: int,
              tokens: list[str] | None = None) -> str | None:
    """启动前检查；返回错误信息，检查通过返回 None。"""
    host = str(host or "").strip()
    if not host:
        return "监听地址不能为空"
    try:
        port_num = int(port)
    except (TypeError, ValueError):
        return f"监听端口无效：{port!r}"
    if not (1 <= port_num <= 65535):
        return f"监听端口必须在 1-65535 之间（当前 {port_num}）"
    if tokens is None:
        tokens = auth_token_pool()
    if not is_loopback_host(host) and not tokens:
        return ("监听地址非回环且鉴权密钥池为空：请先配置至少一个 Bearer Token，"
                "或将监听地址改回 127.0.0.1 / localhost")
    if port_open(host, port_num):
        return f"端口 {port_num} 已被占用（可能已有服务在运行）"
    return None


# ---------------------------------------------------------------------------
# 工具注册表：展示 / 按组禁用（配置键 ``mcp_server.disabled_groups``）
# ---------------------------------------------------------------------------
#: 永远注册、不允许禁用的工具组：``cn_help`` 是宿主的发现/契约入口，禁掉它
#: 之后其它工具组对 Agent 不可见，等于整套 MCP 失效。
ALWAYS_ON_GROUPS: tuple[str, ...] = ("cn_help",)


def registry_summary() -> dict:
    """读取 MCP 工具注册表摘要（供 UI 展示）。

    直接导入 ``mcp/cfergo_mcp/ops`` 的 :data:`GROUPS`（合同层不依赖
    MCP SDK，与 GUI 依赖无冲突），返回::

        {"groups": [{"name", "title", "summary", "op_count",
                     "ops": [{"name", "risk", "returns", "summary"}]}],
         "import_errors": {模块名: 失败原因}}

    某工具组因可选依赖缺失（如 Pillow）导入失败时只是从 ``groups``
    中缺席并记录在 ``import_errors``，与服务器运行时行为一致。
    """
    mcp_dir = project_root() / "mcp"
    root = project_root()
    for path in (str(root), str(mcp_dir)):
        if path not in sys.path:
            sys.path.insert(0, path)
    # 模块名以数字开头（``cfergo_mcp``），不能用 ``from X import`` 语法（
    # Python 会把它当十进制字面量报 SyntaxError），改用 importlib 动态导入。
    import importlib
    _ops = importlib.import_module("cfergo_mcp.ops")
    GROUPS = _ops.GROUPS
    IMPORT_ERRORS = _ops.IMPORT_ERRORS

    groups: list[dict] = []
    for group in GROUPS:
        groups.append({
            "name": group.name,
            "title": group.title,
            "summary": group.summary,
            "op_count": len(group.ops),
            "risks": group.risks(),
            "ops": [{
                "name": spec.name,
                "risk": spec.risk,
                "returns": spec.returns,
                "summary": spec.summary,
            } for spec in group.ops],
        })
    return {
        "groups": groups,
        "import_errors": dict(IMPORT_ERRORS),
        "total_ops": sum(len(g["ops"]) for g in groups),
    }


def load_disabled_groups(store) -> list[str]:
    """读取被禁用的工具组名单（``store['mcp_server']['disabled_groups']``）。"""
    cfg = store.get("mcp_server", default={}) or {}
    disabled = cfg.get("disabled_groups") or []
    return [str(name) for name in disabled if isinstance(name, str)]


def save_disabled_groups(store, names) -> None:
    """保存禁用名单并落盘（存储键 ``mcp_server.disabled_groups``）。"""
    clean = sorted({str(name) for name in names if isinstance(name, str)})
    store.setv(clean, "mcp_server", "disabled_groups")
    store.save()


def apply_disabled_groups(group_names: list[str], disabled: list[str]) -> list[str]:
    """按禁用名单过滤出实际注册的工具组名（``cn_help`` 恒在）。"""
    blocked = {str(name) for name in disabled}
    protect = set(ALWAYS_ON_GROUPS)
    return [name for name in group_names if name not in blocked or name in protect]


#: 所有存活的进程句柄（弱引用），供 atexit 统一回收。
_live_procs: weakref.WeakSet["McpServerProcess"] = weakref.WeakSet()
_atexit_registered = False


def _atexit_cleanup() -> None:
    """进程正常退出时兜底停止所有由本模块拉起的 MCP 子进程。"""
    for handle in list(_live_procs):
        try:
            handle.stop()
        except Exception:  # noqa: BLE001  atexit 里不能抛异常
            pass


class McpServerProcess:
    """一个 MCP HTTP 服务子进程的句柄：启动 / 停止 / 状态 / 输出回调。"""

    def __init__(self) -> None:
        global _atexit_registered
        self._proc: subprocess.Popen | None = None
        self._host = DEFAULT_HOST
        self._port = DEFAULT_PORT
        self._last_error = ""
        # Windows Job Object 兜底：父进程崩溃/强杀时 OS 自动回收子进程。
        from lib import proc_guard
        self._guard = proc_guard.ProcessGuard()
        _live_procs.add(self)
        if not _atexit_registered:
            atexit.register(_atexit_cleanup)
            _atexit_registered = True

    # ------------------------------------------------------------ 状态
    @property
    def running(self) -> bool:
        """本句柄拉起的进程是否仍在运行。"""
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def last_error(self) -> str:
        return self._last_error

    def is_listening(self) -> bool:
        """``host:port`` 是否在监听（不区分是否由本句柄启动）。"""
        return port_open(self._host, self._port)

    # ------------------------------------------------------------ 启动
    def start(self, host: str, port: int,
              on_output: Callable[[str], None] | None = None) -> bool:
        """启动 HTTP 服务。已在运行则先停止旧进程。

        返回是否启动成功（进程成功拉起并存活即视为成功；服务完全就绪由
        界面层用 ``is_listening`` 轮询确认）。
        """
        self._host = host
        self._port = port
        self._last_error = ""
        self.stop()

        err = preflight(host, port)
        if err:
            self._last_error = err
            if on_output:
                on_output(f"[错误] {err}")
            return False

        head = _launch_head()
        if head == ["__missing_worker__"]:
            worker = Path(sys.executable).resolve().parent / MCP_WORKER_EXE
            self._last_error = f"打包版缺少 MCP 服务程序：{worker}"
            if on_output:
                on_output(f"[错误] 打包版缺少 MCP 服务程序：{worker}\n"
                          "[错误] 请使用最新版发布包（含 CFergoMcp.exe）。")
            return False
        cmd = head + ["--http", "--host", str(host), "--port", str(port)]

        def _reader() -> None:
            # 在后台线程里读 stdout/stderr，避免缓冲区写满阻塞子进程
            import threading
            assert self._proc is not None

            def _pump(stream, prefix: str) -> None:
                try:
                    for line in iter(stream.readline, ""):
                        if on_output:
                            on_output(f"{prefix}{line.rstrip()}")
                except Exception:  # noqa: BLE001  读取失败忽略
                    pass

            threading.Thread(
                target=_pump, args=(self._proc.stdout, ""), daemon=True).start()
            threading.Thread(
                target=_pump, args=(self._proc.stderr, ""), daemon=True).start()

        try:
            kwargs: dict[str, Any] = {}
            if os.name == "nt":
                # MCP 子程序是 console 型（日志走管道），不能让它弹黑窗；
                # CREATE_NO_WINDOW 下 stdout/stderr 管道照常工作。
                kwargs["creationflags"] = getattr(
                    subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(project_root()),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **kwargs,
            )
            # OS 级兜底：把子进程绑定到父进程生命周期（Windows Job Object）。
            self._guard.bind(self._proc)
        except OSError as exc:
            self._proc = None
            self._last_error = f"启动失败：{exc}"
            if on_output:
                on_output(f"[错误] 启动失败：{exc}")
            return False

        _reader()
        if on_output:
            on_output(f"[启动] {' '.join(cmd)}")
        return True

    # ------------------------------------------------------------ 停止
    def stop(self) -> None:
        """优雅停止：先 terminate，超时后 kill。"""
        proc = self._proc
        self._proc = None
        # 关闭进程守卫（Windows 下会连带清理 job 内进程）。
        self._guard.close()
        if proc is None:
            return
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=_TERM_GRACE)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# 便捷函数（供界面层直接使用，内部维护一个全局单例句柄）
# ---------------------------------------------------------------------------
_manager = McpServerProcess()


def current_manager() -> McpServerProcess:
    """返回进程内共享的 MCP 服务句柄单例。"""
    return _manager


def probe_status(host: str, port: int) -> dict:
    """探测 MCP HTTP 服务状态（端口 + /__health），返回结构化结果。"""
    listening = port_open(host, port)
    info = health(host, port) if listening else None
    service_ok = bool(
        isinstance(info, dict)
        and str(info.get("service", "")).startswith("CFergo")
    )
    return {
        "listening": listening,
        "host": host,
        "port": port,
        "managed": _manager.running,
        "pid": _manager.pid,
        "script": str(server_script()),
        "health": info,
        "service_ok": service_ok,
    }


def health(host: str, port: int, timeout: float = 1.0) -> dict | None:
    """查询 MCP HTTP 服务的 ``/__health``；失败返回 None。"""
    import urllib.request

    url = f"http://{host}:{port}/__health"
    req = urllib.request.Request(url, headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001  网络/解析/鉴权失败统一降级
        return None


def fetch_sessions(host: str, port: int, timeout: float = 1.0) -> dict | None:
    """查询 HTTP 服务的活跃连接列表（``/__sessions`` 端点）。

    返回结构化快照；服务未监听 / 端点不存在 / 超时 / 非 JSON 时返回 ``None``。
    """
    import urllib.request

    url = f"http://{host}:{port}/__sessions"
    req = urllib.request.Request(url, headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data
    except Exception:  # noqa: BLE001  网络/解析失败统一降级
        return None


def fetch_traces(host: str, port: int, limit: int = 50,
                 session_id: str = "", timeout: float = 1.0) -> dict | None:
    """查询 HTTP 服务的调用轨迹（``/__traces`` 端点）。

    返回结构化快照；服务未监听 / 端点不存在 / 超时 / 非 JSON 时返回 ``None``。
    """
    import urllib.request

    params: dict[str, str] = {"limit": str(max(1, min(int(limit), 500)))}
    if session_id:
        params["session_id"] = session_id
    url = f"http://{host}:{port}/__traces?{urlencode(params)}"
    req = urllib.request.Request(url, headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001  网络/解析失败统一降级
        return None


def auth_headers() -> dict[str, str]:
    """若密钥池非空，返回带第一把有效 Bearer 的请求头（供管理端点调用）。

    服务端对池中任意一把都放行，故这里取第一把即可。若需要逐把尝试，
    可用 :func:`auth_token_pool` 自行构造请求头。
    """
    pool = auth_token_pool()
    return {"Authorization": f"Bearer {pool[0]}"} if pool else {}


def auth_token_pool() -> list[str]:
    """读取当前鉴权密钥池（供 GUI 展示 / 管理端点逐把尝试）。"""
    try:
        mcp_dir = project_root() / "mcp"
        if str(mcp_dir) not in sys.path:
            sys.path.insert(0, str(mcp_dir))
        import importlib
        auth = importlib.import_module("cfergo_mcp.auth")
        return auth.read_token_pool()
    except Exception:  # noqa: BLE001
        return []


def disconnect_session(host: str, port: int, session_id: str,
                       timeout: float = 1.0) -> bool:
    """请求 HTTP 服务断开指定会话；成功返回 True。

    管理端点受 Bearer 鉴权保护，这里自动带上 store 中配置的 token。
    """
    import urllib.request

    # Session IDs are opaque header values. Encode them as one path segment so
    # a malformed or malicious ID cannot change the management endpoint path.
    encoded_id = quote(str(session_id), safe="")
    url = f"http://{host}:{port}/__sessions/{encoded_id}/disconnect"
    req = urllib.request.Request(url, data=b"", method="POST",
                                 headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("ok"))
    except Exception:  # noqa: BLE001  网络/解析/鉴权失败统一降级
        return False
