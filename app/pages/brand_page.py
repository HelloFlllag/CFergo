# -*- coding: utf-8 -*-
"""捐赠 / 捐助者页面：展示项目捐助者头像与名称，右下角悬浮「捐助」按钮。

捐助者名单由云端 ``donate.json`` 控制（列表顺序即展示顺序）。
云端地址可在设置中配置，默认回退到本地打包的 ``static/donors/donate.json``。

数据约定
--------
``donate.json`` 形如::

    {
      "donors": [
        {"name": "示例用户", "avatar": "https://.../avatar.jpg", "note": "备注"}
      ]
    }

- ``name`` 捐助者名称；
- ``avatar`` 头像地址（完整 URL 或本地文件名均可）；
- ``note`` 可选备注。

头像按需下载并缓存到本地，避免每次进页都重复请求；本地同名文件
（``static/donors/<avatar>``）优先级最高，其次云端 URL，再其次网络下载。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from lib.runtime_paths import resource

#: 云端 donate.json 默认地址（可用设置覆盖；空串表示仅用本地文件）
DONATE_CLOUD_URL = ""
#: 本地捐助者数据目录（相对 data_root）
DONORS_DIR = resource("static", "donors")
#: 本地捐助者清单文件（云端不可用时的兜底）
DONORS_JSON = DONORS_DIR / "donate.json"
#: 头像缓存目录（网络头像下载后落盘于此）
AVATAR_CACHE_DIR = DONORS_DIR / "_cache"
#: 头像展示尺寸（像素）
AVATAR_SIZE = 72
#: 每行展示的捐助者卡片数
GRID_COLUMNS = 5
#: 网络请求超时（秒）
FETCH_TIMEOUT = 10.0


def _read_local_donors() -> list[dict]:
    """读取本地 ``donate.json``，返回捐助者列表；失败返回空列表。"""
    try:
        data = json.loads(DONORS_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return _normalize_donors(data)


def _normalize_donors(data) -> list[dict]:
    """把 ``{"donors": [...]}`` 归一化为 ``[{name, avatar, note}, ...]``。"""
    donors = data.get("donors") if isinstance(data, dict) else None
    if not isinstance(donors, list):
        return []
    result: list[dict] = []
    for item in donors:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        result.append({
            "name": name,
            "avatar": str(item.get("avatar") or "").strip(),
            "note": str(item.get("note") or "").strip(),
        })
    return result


def fetch_cloud_donors(url: str, timeout: float = FETCH_TIMEOUT) -> list[dict]:
    """从云端 URL 拉取 ``donate.json`` 并归一化；失败返回空列表。"""
    url = (url or "").strip()
    if not url:
        return []
    try:
        import requests
        rep = requests.get(url, timeout=timeout)
        rep.raise_for_status()
        data = rep.json()
    except Exception:  # noqa: BLE001  网络 / 解析失败均按空处理
        return []
    return _normalize_donors(data)


def _resolve_avatar_source(avatar: str) -> Path | str | None:
    """把 ``avatar`` 字段解析成「本地路径」或「URL」，无法识别返回 None。

    优先级：本地文件（static/donors/ 下）→ 完整 URL → 空。
    """
    avatar = (avatar or "").strip()
    if not avatar:
        return None
    parsed = urlparse(avatar)
    if parsed.scheme in ("http", "https"):
        return avatar
    local = (DONORS_DIR / avatar).resolve()
    if local.is_file():
        return local
    return None


def _download_avatar(url: str) -> Path | None:
    """下载头像到本地缓存，返回缓存路径；失败返回 None。"""
    AVATAR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        import requests
        rep = requests.get(url, timeout=FETCH_TIMEOUT)
        rep.raise_for_status()
        data = rep.content
        if not data:
            return None
    except Exception:  # noqa: BLE001
        return None
    # 按扩展名落盘（URL 无扩展名时按内容魔数推断，简单起见先看 URL）
    suffix = Path(urlparse(url).path).suffix.lower() or ".jpg"
    if suffix not in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"):
        suffix = ".jpg"
    import hashlib
    name = hashlib.md5(url.encode("utf-8")).hexdigest()[:16] + suffix
    path = AVATAR_CACHE_DIR / name
    try:
        if not path.exists():
            path.write_bytes(data)
        return path
    except OSError:
        return None


def _circular_pixmap(source: Path | str, size: int) -> QPixmap | None:
    """把头像居中裁切为圆形；文件缺失 / 无法加载返回 None。"""
    pm = QPixmap(str(source))
    if pm.isNull():
        return None
    side = min(pm.width(), pm.height())
    pm = pm.copy((pm.width() - side) // 2, (pm.height() - side) // 2,
                 side, side).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(QRectF(0, 0, size, size))
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pm)
    painter.end()
    return out


class _DonorCard(QWidget):
    """单个捐助者卡片：圆形头像 + 名称（可选备注）。"""

    def __init__(self, theme, donor: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("toolcard")
        self.setFixedHeight(150)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 14)
        layout.setSpacing(8)

        # 头像（缺失时显示首字圆形占位）
        source = _resolve_avatar_source(donor["avatar"])
        if isinstance(source, str):  # URL：先尝试下载
            cached = _download_avatar(source)
            source = cached if cached is not None else source
        avatar = _circular_pixmap(source, AVATAR_SIZE) if source else None

        avatar_label = QLabel()
        avatar_label.setFixedSize(AVATAR_SIZE, AVATAR_SIZE)
        avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if avatar is not None:
            avatar_label.setPixmap(avatar)
        else:
            avatar_label.setText(donor["name"][:1])
            avatar_label.setStyleSheet(
                f"font-size: {AVATAR_SIZE // 2}px; font-weight: 700;"
                f" color: {theme.accent_fg};"
                f" background-color: {theme.accent}; border-radius:"
                f" {AVATAR_SIZE // 2}px;")

        # 头像水平居中
        avatar_row = QHBoxLayout()
        avatar_row.addStretch(1)
        avatar_row.addWidget(avatar_label)
        avatar_row.addStretch(1)
        layout.addLayout(avatar_row)

        name = QLabel(donor["name"])
        name.setStyleSheet("font-size: 14px; font-weight: 600;")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(name)

        if donor["note"]:
            note = QLabel(donor["note"])
            note.setObjectName("caption")
            note.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(note)

        layout.addStretch(1)


class BrandPage(QWidget):
    """捐赠 / 捐助者页面。"""

    #: 云端名单拉取完成（结果 list[dict]）
    _donors_ready = Signal(list)

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._donors: list[dict] = []
        self._build()
        self._donors_ready.connect(self._apply_donors)
        self._load_donors()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        root.addWidget(scroll)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)
        scroll.setWidget(container)

        layout.addWidget(self._build_brand())

        self._donors_card = self._build_donors_host()
        layout.addWidget(self._donors_card)
        layout.addStretch(1)

    def _build_brand(self) -> QWidget:
        card = QWidget()
        card.setObjectName("card")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)

        text = QVBoxLayout()
        text.setSpacing(4)
        title = QLabel("28zenro")
        title.setObjectName("title")
        text.addWidget(title)
        subtitle = QLabel("Hello World CTF 编解码与密码学工具箱")
        subtitle.setObjectName("caption")
        subtitle.setWordWrap(True)
        text.addWidget(subtitle)
        layout.addLayout(text, 1)
        return card

    def _build_donors_host(self) -> QWidget:
        """捐助者网格的宿主容器（内容随名单加载重建）。"""
        host = QWidget()
        self._donors_layout = QVBoxLayout(host)
        self._donors_layout.setContentsMargins(0, 0, 0, 0)
        self._donors_layout.setSpacing(0)
        return host

    def _apply_donors(self, donors: list[dict]) -> None:
        """把最终名单渲染进宿主容器（卡片 + 网格）。"""
        # 清空旧内容
        while self._donors_layout.count():
            item = self._donors_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        card = QWidget()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(12)

        heading = QLabel("捐助者")
        heading.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(heading)

        if not donors:
            caption = QLabel(
                "暂无捐助者数据。请在云端或 static/donors/donate.json 中配置"
                "捐助者名单（name 为名称，avatar 为头像地址）。")
            caption.setObjectName("caption")
            caption.setWordWrap(True)
            layout.addWidget(caption)
        else:
            grid = QGridLayout()
            grid.setSpacing(10)
            for i, donor in enumerate(donors):
                grid.addWidget(
                    _DonorCard(self.theme, donor),
                    i // GRID_COLUMNS, i % GRID_COLUMNS)
            for col in range(GRID_COLUMNS):
                grid.setColumnStretch(col, 1)
            layout.addLayout(grid)

        self._donors_layout.addWidget(card)
        self._donors = donors

    # ------------------------------------------------------------- 数据加载
    def _load_donors(self) -> None:
        """先同步读本地兜底，再后台拉云端覆盖。"""
        local = _read_local_donors()
        self._apply_donors(local)

        cloud_url = self._cloud_url()
        if not cloud_url:
            return

        def worker() -> None:
            result = fetch_cloud_donors(cloud_url)
            if result:
                self._donors_ready.emit(result)

        threading.Thread(target=worker, daemon=True).start()

    def _cloud_url(self) -> str:
        """云端 donate.json 地址：设置 > 默认常量。"""
        from app.store import SettingsStore
        url = self.store.get("donate", "cloud_url", default=DONATE_CLOUD_URL)
        return str(url or "").strip() or DONATE_CLOUD_URL

    def _open_donate(self) -> None:
        from app.widgets.donate_dialog import DonateDialog
        dialog = DonateDialog(self.theme, self)
        dialog.exec()

    # ----------------------------------------------------------- 悬浮定位
    def set_theme(self, palette) -> None:
        self.theme = palette
        # 主题切换后重建（占位头像颜色随主题变化）
        self._apply_donors(self._donors)
