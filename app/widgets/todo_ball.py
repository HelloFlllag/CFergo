# -*- coding: utf-8 -*-
"""右下角圆形悬浮球：显示未完成待办数量，点击弹出居中待办对话框。

悬浮球作为主窗口 ``stackedWidget`` 的浮层子控件，锚定右下角（与
:class:`TaskStatusBar` 的警示卡片堆错开，悬浮球恒在右下角、卡片堆在其上方）。

行为
----
- 圆形按钮，中间显示未完成待办数量（1 个显示「1」，0 个隐藏整个球）；
- 点击居中弹出对话框：列出全部待办标题，点击某条标题显示其 Markdown 内容；
- 待办数据变化后调用 :meth:`refresh` 更新计数与对话框内容。

居中弹出对话框复用 :class:`TodoCenterDialog`（独立于悬浮球，也可被页面
顶部的圆形图标触发）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import todo
from app.pages.todo_page import render_markdown

#: 悬浮球直径（像素）
_BALL_SIZE = 48
#: 悬浮球距父控件右 / 下边距
_BALL_MARGIN = 20
#: 悬浮球上抬高度，避开右下角警示卡片堆
_BALL_RAISE = 72


class TodoCenterDialog(QDialog):
    """居中弹出：列出待办标题，点击标题显示 Markdown 内容。"""

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self.setWindowTitle("待办事项")
        self.resize(640, 520)
        self.setModal(True)
        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        header = QLabel("待办事项")
        header.setObjectName("title")
        layout.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(10)

        # 左：标题列表
        self.list = QListWidget()
        self.list.setObjectName("io")
        self.list.setFixedWidth(220)
        self.list.itemClicked.connect(self._on_item_clicked)
        body.addWidget(self.list)

        # 右：内容预览
        right = QVBoxLayout()
        right.setSpacing(6)

        self.detail_title = QLabel("")
        self.detail_title.setObjectName("section")
        self.detail_title.setWordWrap(True)
        right.addWidget(self.detail_title)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("caption")
        self.meta_label.setWordWrap(True)
        right.addWidget(self.meta_label)

        self.detail = QTextEdit()
        self.detail.setObjectName("io")
        self.detail.setReadOnly(True)
        right.addWidget(self.detail, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("ghbtn")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        right.addLayout(btn_row)

        right_widget = QWidget()
        right_widget.setLayout(right)
        body.addWidget(right_widget, stretch=1)

        layout.addLayout(body, stretch=1)

    # -------------------------------------------------------------- 数据
    def reload(self) -> None:
        self.list.clear()
        items = todo.all_todos(self.store)
        for t in items:
            title = t.get("title", "")
            done = bool(t.get("done"))
            prefix = "✅ " if done else "○ "
            item = QListWidgetItem(prefix + title)
            item.setData(Qt.ItemDataRole.UserRole, t.get("id"))
            if done:
                from PySide6.QtGui import QFont
                f = item.font()
                f.setStrikeOut(True)
                item.setFont(f)
                item.setForeground(Qt.GlobalColor.gray)
            self.list.addItem(item)
        if items:
            self.list.setCurrentRow(0)
            self._show_item(items[0])
        else:
            self.detail_title.setText("暂无待办")
            self.meta_label.setText("")
            self.detail.setHtml("<i>还没有待办事项，去侧边栏「待办」页添加吧。</i>")

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        todo_id = item.data(Qt.ItemDataRole.UserRole)
        target = next((t for t in todo.all_todos(self.store)
                       if t.get("id") == todo_id), None)
        if target is not None:
            self._show_item(target)

    def _show_item(self, t: dict) -> None:
        self.detail_title.setText(t.get("title", ""))
        meta = t.get("time", "")
        if t.get("group"):
            meta = (f"分组：{t['group']}"
                    + (f"　·　⏰ {meta}" if meta else ""))
        elif meta:
            meta = f"⏰ {meta}"
        self.meta_label.setText(meta)
        self.meta_label.setVisible(bool(meta))

        content = t.get("content", "")
        if content.strip():
            self.detail.setHtml(render_markdown(content))
        else:
            self.detail.setHtml("<i>（无内容）</i>")


class TodoBall(QPushButton):
    """圆形悬浮球：显示未完成待办数，点击弹出居中对话框。"""

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._dialog: TodoCenterDialog | None = None
        self.setObjectName("todoBall")
        self.setFixedSize(_BALL_SIZE, _BALL_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("待办事项")
        self.clicked.connect(self._open_dialog)
        self._restyle()
        # 待办增删改后自动刷新计数（跨线程信号自动排队到主线程）
        todo.hub().changed.connect(self.refresh)
        self.refresh()

    # -------------------------------------------------------------- 样式
    def _restyle(self) -> None:
        """圆形按钮样式：accent 填充 + 白色数字，圆角 = 半径。"""
        p = self.theme
        radius = _BALL_SIZE // 2
        self.setStyleSheet(
            f"""
            QPushButton#todoBall {{
                background-color: {p.accent};
                color: {p.accent_fg};
                border: none;
                border-radius: {radius}px;
                font-size: 18px;
                font-weight: 700;
            }}
            QPushButton#todoBall:hover {{
                background-color: {p.accent_hover};
            }}
            """
        )

    def set_theme(self, palette) -> None:
        self.theme = palette
        self._restyle()

    # -------------------------------------------------------------- 计数
    def refresh(self) -> None:
        """更新计数与显隐：0 个隐藏，否则显示数量。"""
        count = todo.active_count(self.store)
        if count <= 0:
            self.hide()
            return
        self.setText(str(count))
        self.show()
        self.raise_()
        self._reposition()

    # -------------------------------------------------------------- 定位
    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move(parent.width() - _BALL_SIZE - _BALL_MARGIN,
                      parent.height() - _BALL_SIZE - _BALL_MARGIN - _BALL_RAISE)

    def resizeEvent(self, event) -> None:  # noqa: N802  Qt 命名约定
        super().resizeEvent(event)
        self._reposition()

    def showEvent(self, event) -> None:  # noqa: N802  Qt 命名约定
        super().showEvent(event)
        self._reposition()

    # -------------------------------------------------------------- 弹窗
    def _open_dialog(self) -> None:
        dialog = TodoCenterDialog(self.theme, self.store, self)
        self._dialog = dialog
        dialog.show()
