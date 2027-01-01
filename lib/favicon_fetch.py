# -*- coding: utf-8 -*-
"""网站图标（favicon）抓取与本地缓存。

本模块只做纯逻辑，不依赖 Qt，供「快捷访问」页在后台线程里调用：

1. 按「根路径图标」尝试：``http(s)://域名/favicon.ico``、``/favicon.png``、
   ``/apple-touch-icon.png``、``/apple-touch-icon-precomposed.png``；
2. 回退到 Google / DuckDuckGo 等公共 favicon 服务；
3. 校验响应确实是图片（按魔数或 Content-Type），落盘到本地图标缓存目录。

自动获取时一律用 ``http(s)://域名/图标`` 这类最简逻辑，不解析页面里带路径的
``<link rel="icon">`` 链接，避免被 ``/static/...``、``/assets/...`` 等复杂路径干扰。

网络请求统一走 :func:`lib.proxy_pool.make_session`，与其它 Web 工具共用
全局代理池；当全局代理启用但池内无可用代理时会抛
:class:`lib.proxy_pool.ProxyPoolError`，由页面层提示用户。
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from urllib.parse import urlparse

import requests

from lib import proxy_pool

#: 单次请求超时（秒）
DEFAULT_TIMEOUT = 8
#: 图标文件大小上限（2 MB），避免有些站点把整张图 / HTML 当 favicon 返回
MAX_ICON_BYTES = 2 * 1024 * 1024

#: 公共 favicon 兜底服务（{host} 会被替换成域名）
THIRD_PARTY_SOURCES: tuple[str, ...] = (
    "https://www.google.com/s2/favicons?domain={host}&sz=128",
    "https://icons.duckduckgo.com/ip3/{host}.ico",
    "https://api.faviconkit.com/{host}/128",
)
#: 公共服务的连接通常比目标站点慢，单独用更短的超时避免拖太久
THIRD_PARTY_TIMEOUT = 3.5

#: 允许落盘 / 作为自定义图标导入的扩展名（Qt 能读的常见图片格式）
IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".bmp", ".cur", ".gif", ".ico", ".jfif", ".jpeg", ".jpg", ".pbm",
    ".pgm", ".png", ".ppm", ".svg", ".svgz", ".tga", ".tif", ".tiff",
    ".wbmp", ".webp", ".xbm", ".xpm",
)

_CTYPE_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/x-icon": ".ico",
    "image/vnd.microsoft.icon": ".ico",
    "image/bmp": ".bmp",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/tiff": ".tif",
}


class FaviconError(ValueError):
    """抓取 / 保存网站图标失败时抛出的统一异常。"""


# ---------------------------------------------------------------------------
# URL / 图片格式工具
# ---------------------------------------------------------------------------
def normalize_url(url: str) -> str:
    """补全协议并校验 URL；非法时抛 :class:`FaviconError`。"""
    text = str(url or "").strip()
    if not text:
        raise FaviconError("链接为空")
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise FaviconError("链接格式不正确，需以 http:// 或 https:// 开头")
    return text


def host_of(url: str) -> str:
    """取 URL 的主机名（不含端口），失败返回空串。"""
    try:
        return (urlparse(normalize_url(url)).hostname or "").lower()
    except FaviconError:
        return ""


def sniff_extension(data: bytes, content_type: str = "") -> str:
    """按图片魔数（优先）或 Content-Type 推断扩展名；无法识别返回空串。"""
    if not data:
        return ""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\x00\x00\x01\x00"):
        return ".ico"
    if data.startswith(b"\x00\x00\x02\x00"):
        return ".cur"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return ".gif"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:2] == b"BM":
        return ".bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"II*\x00") or data.startswith(b"MM\x00*"):
        return ".tif"

    head = data[:2048].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith(b"<svg") or b"<svg" in head[:1024]:
        return ".svg"

    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    return _CTYPE_EXT.get(ctype, "")


def is_image_bytes(data: bytes, content_type: str = "") -> bool:
    """判断字节是否是受支持的图片（避免把 HTML 404 页当图标缓存）。"""
    return bool(data) and len(data) <= MAX_ICON_BYTES and bool(
        sniff_extension(data, content_type))


def _icon_digest(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()[:16]


def _safe_extension(ext: str) -> str:
    ext = str(ext or "").lower().strip()
    if not ext.startswith("."):
        ext = "." + ext
    return ext if ext in IMAGE_EXTENSIONS else ""


# ---------------------------------------------------------------------------
# 下载
# ---------------------------------------------------------------------------
def _fetch_candidate(session: requests.Session, candidate: str,
                     timeout: float) -> bytes | None:
    """下载单个候选图标；不是图片 / 请求失败返回 None。"""
    try:
        resp = session.get(
            candidate, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": proxy_pool.USER_AGENT})
    except requests.RequestException:
        return None
    if resp.status_code >= 400:
        return None
    data = resp.content
    if not is_image_bytes(data, resp.headers.get("Content-Type", "")):
        return None
    return data


def fetch_favicon(url: str, timeout: float = DEFAULT_TIMEOUT,
                  session: requests.Session | None = None,
                  log=None) -> bytes:
    """抓取 ``url`` 对应网站的 favicon，返回图片字节。

    依次尝试：根目录 favicon.ico / favicon.png → apple-touch-icon →
    公共 favicon 服务。全部失败时抛 :class:`FaviconError`。
    """
    target = normalize_url(url)
    own_session = session is None
    if own_session:
        session = proxy_pool.make_session("quick_access")
    session.headers.setdefault("User-Agent", proxy_pool.USER_AGENT)

    try:
        parsed = urlparse(target)
        host = (parsed.hostname or "").lower()
        origin = f"{parsed.scheme}://{parsed.netloc}"

        # 只按「根路径图标」尝试，不解析页面里带路径的 icon 链接：
        # 自动获取时一律用 http(s)://域名/图标 这类最简逻辑，避免被页面上
        # /static/... /assets/... 等复杂路径干扰。
        candidates: list[tuple[str, float]] = [
            (f"{origin}/favicon.ico", timeout),
            (f"{origin}/favicon.png", timeout),
            (f"{origin}/apple-touch-icon.png", timeout),
            (f"{origin}/apple-touch-icon-precomposed.png", timeout),
        ]
        if host:
            for template in THIRD_PARTY_SOURCES:
                candidates.append((
                    template.format(host=host),
                    min(timeout, THIRD_PARTY_TIMEOUT),
                ))

        seen: set[str] = set()
        for candidate, candidate_timeout in candidates:
            candidate = candidate.strip()
            if not candidate or candidate in seen:
                continue
            seen.add(candidate)
            if log:
                log(f"尝试获取图标：{candidate}")
            data = _fetch_candidate(session, candidate, candidate_timeout)
            if data:
                if log:
                    log(f"图标获取成功：{candidate}")
                return data
    finally:
        if own_session:
            session.close()

    raise FaviconError("没有找到可用的网站图标")


# ---------------------------------------------------------------------------
# 落盘
# ---------------------------------------------------------------------------
def save_icon_bytes(data: bytes, directory: str | Path) -> str:
    """把图标字节写入缓存目录（按内容去重），返回本地文件路径。"""
    if not is_image_bytes(data):
        raise FaviconError("下载到的内容不是有效图片")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    ext = sniff_extension(data) or ".png"
    path = directory / f"favicon_{_icon_digest(data)}{ext}"
    if not path.exists():
        path.write_bytes(data)
    return str(path)


def copy_icon_file(source: str | Path, directory: str | Path) -> str:
    """把用户选择的本地图片复制进缓存目录，返回缓存文件路径。

    保留原扩展名（Qt 支持的图片类型都接受），无法识别扩展名时按内容探测；
    内容完全相同的图片会复用同一个缓存文件。
    """
    src = Path(source)
    if not src.is_file():
        raise FaviconError(f"图片文件不存在：{source}")
    try:
        data = src.read_bytes()
    except OSError as exc:
        raise FaviconError(f"读取图片失败：{exc}") from exc
    if not data:
        raise FaviconError("图片文件为空")

    ext = _safe_extension(src.suffix) or sniff_extension(data)
    if not ext:
        ext = src.suffix.lower() or ".png"

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f"custom_{_icon_digest(data)}{ext}"
    if not dest.exists():
        try:
            shutil.copyfile(src, dest)
        except OSError as exc:
            raise FaviconError(f"复制图片失败：{exc}") from exc
    return str(dest)


def fetch_and_save_icon(url: str, directory: str | Path,
                        timeout: float = DEFAULT_TIMEOUT,
                        log=None) -> str:
    """抓取 favicon 并落盘，返回本地路径（供后台线程直接调用）。"""
    data = fetch_favicon(url, timeout=timeout, log=log)
    return save_icon_bytes(data, directory)
