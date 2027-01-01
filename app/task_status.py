# -*- coding: utf-8 -*-
"""全局任务状态中枢：跨线程广播「后台任务进行中 / 完成 / 失败」。

设计
----
与 :mod:`app.runtime_log` 同一套模式：任何线程（主线程 / QThread / 裸
threading 线程）都可直接调用，写入 Qt 信号后由 Qt 自动排队投递到主线程
订阅者（右下角警示便签卡片堆），因此卡片刷新永远是主线程安全的。

每个后台任务有一个唯一 ``task_id``：任务开始（``start``）时注册，
结束时（``done`` / ``fail``）按同一个 id 更新状态，供卡片堆把「进行中」
原地切换成「已完成 / 失败」。多个任务并发时各占一张卡片，互不覆盖。

本模块只依赖 PySide6 的 QtCore（QObject/Signal），不依赖任何页面。
"""

from __future__ import annotations

import itertools
import threading

from PySide6.QtCore import QObject, Signal

#: 任务 id 生成器（进程内唯一）
_ID_SEQ = itertools.count(1)


class TaskStatus(QObject):
    """任务状态中枢：线程安全广播 + 卡片堆订阅。"""

    #: 任务开始（task_id int，任务名 str）
    started = Signal(int, str)
    #: 任务结束（task_id int，是否成功 bool，文案 str）
    finished = Signal(int, bool, str)

    def start(self, name: str) -> int:
        """注册一个进行中的任务并广播，返回任务 id。

        ``name`` 为展示用任务名（如「密码 Fuzz」「Web Fuzz」）。
        """
        task_id = next(_ID_SEQ)
        self.started.emit(task_id, name)
        return task_id

    def done(self, task_id: int, name: str) -> None:
        """广播任务成功结束。"""
        self.finished.emit(task_id, True, name)

    def fail(self, task_id: int, name: str, message: str = "") -> None:
        """广播任务失败；``message`` 为失败原因（可空）。"""
        self.finished.emit(task_id, False, f"{name}：{message}" if message else name)


# ---------------------------------------------------------------------------
# 进程级单例（懒创建，首次使用时生成）
# ---------------------------------------------------------------------------
_HUB: TaskStatus | None = None
_HUB_LOCK = threading.Lock()


def hub() -> TaskStatus:
    """取全局任务状态中枢单例。"""
    global _HUB
    if _HUB is None:
        with _HUB_LOCK:
            if _HUB is None:
                _HUB = TaskStatus()
    return _HUB
