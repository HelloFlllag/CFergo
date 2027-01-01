# -*- coding: utf-8 -*-
"""统一的任务完成系统通知。

订阅全局任务状态中枢 :mod:`app.task_status`，任何工具（Fuzz / 爆破 / 扫描 /
编解码等）后台任务结束（成功或失败）时，通过 ``QSystemTrayIcon.showMessage``
弹出 Windows 系统通知，与「番茄时钟」使用同一套通知机制。

设计
----
- 只依赖 PySide6 的 QtGui（QSystemTrayIcon/QIcon/QGuiApplication），
  不依赖任何页面；由主窗口在启动时实例化并持有，跨线程信号经 Qt 排队
  投递到主线程回调，因此弹通知永远是主线程安全的。
- 系统托盘不可用时静默降级（不弹窗、不报错）。
- 可通过 ``enabled`` 属性动态开关（对应设置里的全局开关）。

全局开关
--------
配置项 ``notifications.task_done``（bool，默认 True）控制是否在任务完成时
发通知；由设置页读写，本模块每次触发时实时读取 store。
"""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from app import task_status

#: 应用名（通知标题用）
APP_TITLE = "28zenro"
#: 通知停留时长（毫秒）
_DURATION_MS = 5000


class TaskNotifier:
    """订阅任务中枢，任务完成时弹系统通知。"""

    def __init__(self, store) -> None:
        self._store = store
        self._tray: QSystemTrayIcon | None = None
        # 订阅全局中枢：信号跨线程自动排队，回调只在主线程执行
        task_status.hub().finished.connect(self._on_finished)

    # ------------------------------------------------------------------ 开关
    def _enabled(self) -> bool:
        """读取全局开关（默认 True）。"""
        return bool(self._store.get("notifications", "task_done", default=True))

    def set_enabled(self, enabled: bool) -> None:
        """显式设置开关（供设置页立即生效）。"""
        self._store.setv(bool(enabled), "notifications", "task_done")
        self._store.save()

    # ------------------------------------------------------------------ 通知
    def _on_finished(self, task_id: int, ok: bool, message: str) -> None:
        if not self._enabled():
            return
        title = "任务完成" if ok else "任务失败"
        body = str(message or ("" if ok else "未知错误"))
        self.show(title, body, ok)

    def show(self, title: str, body: str, ok: bool = True) -> None:
        """弹系统通知；托盘不可用时静默降级。"""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = QSystemTrayIcon.MessageIcon.Information \
            if ok else QSystemTrayIcon.MessageIcon.Warning
        self._ensure_tray()
        if self._tray is not None:
            self._tray.showMessage(
                title, body, icon, _DURATION_MS)

    def _ensure_tray(self) -> None:
        if self._tray is not None:
            return
        tray = QSystemTrayIcon(self._parent())
        try:
            app = QGuiApplication.instance()
            icon = QIcon()
            if app is not None and app.windowIcon() is not None \
                    and not app.windowIcon().isNull():
                icon = app.windowIcon()
            if icon.isNull():
                # 无可用图标时用一个 1x1 空白图标兜底（showMessage 需要图标）
                from PySide6.QtGui import QPixmap, QPainter, QColor
                pm = QPixmap(1, 1)
                pm.fill(QColor(0, 0, 0, 0))
                icon = QIcon(pm)
            tray.setIcon(icon)
        except Exception:  # noqa: BLE001  图标取不到不影响通知
            pass
        tray.show()
        self._tray = tray

    def _parent(self):
        """托盘父对象：取主窗口（若已注册）或 None。"""
        try:
            return QGuiApplication.instance().topLevelWindows()[0]
        except (AttributeError, IndexError):
            return None

    def shutdown(self) -> None:
        """退出时隐藏托盘图标。"""
        if self._tray is not None:
            self._tray.hide()
            self._tray = None


# ---------------------------------------------------------------------------
# 进程级单例（懒创建）
# ---------------------------------------------------------------------------
_NOTIFIER: TaskNotifier | None = None


def install(store) -> TaskNotifier:
    """创建（或返回已有的）全局任务通知器，供主窗口启动时调用。"""
    global _NOTIFIER
    if _NOTIFIER is None:
        _NOTIFIER = TaskNotifier(store)
    return _NOTIFIER


def notifier() -> TaskNotifier | None:
    """取全局通知器单例（未安装时返回 None）。"""
    return _NOTIFIER
