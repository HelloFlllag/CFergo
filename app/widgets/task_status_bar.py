# -*- coding: utf-8 -*-
"""右下角警示便签卡片堆：后台任务进行中 / 已完成的悬浮提示。

浮在主窗口内容区右下角（不占布局、不遮导航栏）。每个后台任务对应
一张独立卡片，多任务并发时垂直堆叠：

- **进行中**：⏳ + 任务名 + 不确定进度条（无限滚动，绝不编造百分比）；
- **已完成**：✅ 绿色，进度条消失，一直保留；
- **失败**：❌ 红色，一直保留。

每张卡片右侧有 ✕ 按钮可单独关闭；全部卡片关闭后容器自动隐藏。
卡片经 :mod:`app.task_status` 中枢按唯一 ``task_id`` 精确更新，互不覆盖。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app import task_status

#: 卡片固定宽度（保证多行文案不撑爆）
_CARD_WIDTH = 260
#: 容器距父控件（stackedWidget）右 / 下边距
_MARGIN = 16


class _TaskCard(QFrame):
    """单张任务卡片。"""

    def __init__(self, task_id: int, name: str, theme, parent=None) -> None:
        super().__init__(parent)
        self.task_id = task_id
        self.theme = theme
        self.setObjectName("taskCard")
        self.setFixedWidth(_CARD_WIDTH)
        self._build()
        self._set_running(name)

    def _build(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(8)

        # 状态文字（⏳ 进行中 / ✅ 已完成 / ❌ 失败）
        self._label = QLabel("")
        self._label.setWordWrap(True)
        layout.addWidget(self._label, stretch=1)

        # 不确定进度条（仅进行中显示）
        self._bar = QProgressBar()
        self._bar.setRange(0, 0)
        self._bar.setFixedSize(44, 4)
        self._bar.setTextVisible(False)
        layout.addWidget(self._bar, 0, Qt.AlignVCenter)

        # 关闭按钮
        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("ghbtn")
        self._close_btn.setFixedSize(22, 22)
        self._close_btn.setToolTip("关闭此提示")
        layout.addWidget(self._close_btn, 0, Qt.AlignTop)

    # ------------------------------------------------------------------ 状态
    def _set_running(self, name: str) -> None:
        self._label.setText(f"⏳ {name} 进行中…")
        self._label.setObjectName("caption")
        self._bar.show()
        self._restyle_label()

    def set_done(self, name: str) -> None:
        self._label.setText(f"✅ {name} 已完成")
        self._label.setObjectName("status-ok")
        self._bar.hide()
        self._restyle_label()

    def set_fail(self, message: str) -> None:
        self._label.setText(f"❌ {message}")
        self._label.setObjectName("status-err")
        self._bar.hide()
        self._restyle_label()

    def _restyle_label(self) -> None:
        self._label.style().unpolish(self._label)
        self._label.style().polish(self._label)


class TaskStatusBar(QWidget):
    """右下角卡片堆容器（透明，不拦截鼠标穿透区域）。"""

    def __init__(self, theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.setObjectName("taskStatusBar")
        #: task_id -> 卡片
        self._cards: dict[int, _TaskCard] = {}
        self._build()
        # 订阅全局中枢（信号跨线程自动排队，回调只在主线程执行）
        task_status.hub().started.connect(self._on_started)
        task_status.hub().finished.connect(self._on_finished)
        self.hide()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, _MARGIN, _MARGIN)
        layout.setSpacing(8)
        layout.addStretch(1)  # 卡片堆压在右下角

    def _reposition(self) -> None:
        """按自身尺寸锚定到父控件（stackedWidget）右下角。"""
        parent = self.parentWidget()
        if parent is not None:
            self.move(parent.width() - self.width(),
                      parent.height() - self.height())

    def resizeEvent(self, event) -> None:  # noqa: N802  Qt 命名约定
        super().resizeEvent(event)
        self._reposition()

    def showEvent(self, event) -> None:  # noqa: N802  Qt 命名约定
        super().showEvent(event)
        self._reposition()

    # ------------------------------------------------------------------ 状态
    def _on_started(self, task_id: int, name: str) -> None:
        """新任务：追加一张进行中卡片。"""
        card = _TaskCard(task_id, name, self.theme, self)
        card._close_btn.clicked.connect(lambda: self._dismiss(task_id))
        self._cards[task_id] = card
        self.layout().insertWidget(self.layout().count() - 1, card)
        self._refresh_visibility()

    def _on_finished(self, task_id: int, ok: bool, message: str) -> None:
        """任务结束：原地切换对应卡片为已完成 / 失败。"""
        card = self._cards.get(task_id)
        if card is None:
            return
        if ok:
            card.set_done(message)
        else:
            card.set_fail(message)

    def _dismiss(self, task_id: int) -> None:
        """关闭并销毁一张卡片。"""
        card = self._cards.pop(task_id, None)
        if card is not None:
            card.deleteLater()
        self._refresh_visibility()

    def _refresh_visibility(self) -> None:
        """无卡片时隐藏容器，否则显示并重新锚定右下角。"""
        self.setVisible(bool(self._cards))
        if self._cards:
            self.adjustSize()
            self._reposition()

    # ------------------------------------------------------------------ 主题
    def set_theme(self, palette) -> None:
        self.theme = palette
        for card in self._cards.values():
            card.theme = palette
