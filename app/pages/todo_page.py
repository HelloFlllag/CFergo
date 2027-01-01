# -*- coding: utf-8 -*-
"""待办事项页（侧边栏「待办」入口）。

在侧边栏注册一个「待办」页，管理待办事项：

- 增加 / 删除 / 分组 / 时间定义（暂不写定时任务）；
- 完成 / 关闭、随时修改标题与内容；
- 内容支持 Markdown（点击「渲染」在弹窗里预览）；
- 点击页面顶部的圆形图标居中弹出待办对话框（列出标题，点击标题显示内容）。

悬浮球（右下角圆形计数按钮）由 :mod:`app.widgets.todo_ball` 提供，
本页与悬浮球共用 :mod:`app.todo` 数据层，读写同一份 ``store`` 配置。
"""

from __future__ import annotations

import markdown

from PySide6.QtCore import Qt, QDateTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app import todo

#: 未分组待办在列表里的显示分组名
_GROUP_NONE_LABEL = "未分组"

#: markdown 扩展集（与 markdown_page 保持一致）
_MD_EXTENSIONS = ["extra", "tables", "fenced_code", "toc", "sane_lists"]


def render_markdown(text: str) -> str:
    """把 Markdown 源码渲染成 HTML（本地渲染，离线可用）。"""
    try:
        return markdown.markdown(text or "", extensions=_MD_EXTENSIONS)
    except Exception:  # noqa: BLE001  渲染失败退回原文
        return text or ""


class TodoPage(QWidget):
    """待办管理页：列表 + 编辑表单 + 分组过滤。"""

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._current_group: str = ""  # 空 = 显示全部
        self._build_ui()
        self.reload()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        scroll.setWidget(container)

        # 顶部：标题 + 操作按钮
        title = QLabel("待办事项")
        title.setObjectName("title")
        layout.addWidget(title)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.add_btn = QPushButton("＋ 新增待办")
        self.add_btn.setObjectName("ghbtn-primary")
        self.add_btn.clicked.connect(self._on_add)
        top_bar.addWidget(self.add_btn)

        self.complete_btn = QPushButton("完成/取消完成")
        self.complete_btn.setObjectName("ghbtn")
        self.complete_btn.clicked.connect(self._on_toggle_done)
        top_bar.addWidget(self.complete_btn)

        self.edit_btn = QPushButton("编辑")
        self.edit_btn.setObjectName("ghbtn")
        self.edit_btn.clicked.connect(self._on_edit)
        top_bar.addWidget(self.edit_btn)

        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("ghbtn-danger")
        self.delete_btn.clicked.connect(self._on_delete)
        top_bar.addWidget(self.delete_btn)

        self.view_btn = QPushButton("预览 Markdown")
        self.view_btn.setObjectName("ghbtn")
        self.view_btn.clicked.connect(self._on_view)
        top_bar.addWidget(self.view_btn)

        top_bar.addStretch(1)
        layout.addLayout(top_bar)

        # 分组过滤
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_label = QLabel("分组：")
        filter_label.setObjectName("caption")
        filter_row.addWidget(filter_label)

        self.group_combo = QComboBox()
        self.group_combo.currentTextChanged.connect(self._on_group_filter)
        filter_row.addWidget(self.group_combo, stretch=1)

        self.new_group_btn = QPushButton("新建分组")
        self.new_group_btn.setObjectName("ghbtn")
        self.new_group_btn.clicked.connect(self._on_new_group)
        filter_row.addWidget(self.new_group_btn)

        self.del_group_btn = QPushButton("删除分组")
        self.del_group_btn.setObjectName("ghbtn")
        self.del_group_btn.clicked.connect(self._on_delete_group)
        filter_row.addWidget(self.del_group_btn)

        layout.addLayout(filter_row)

        # 待办列表
        self.list = QListWidget()
        self.list.setObjectName("io")
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.itemDoubleClicked.connect(self._on_view)
        layout.addWidget(self.list, stretch=1)

        # 底部提示
        self.status_label = QLabel("")
        self.status_label.setObjectName("status-info")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

    # -------------------------------------------------------------- 数据刷新
    def reload(self) -> None:
        """重读 store 并刷新列表与分组下拉。"""
        self._refresh_group_combo()
        self._refresh_list()

    def _refresh_group_combo(self) -> None:
        current = self.group_combo.currentText() if self.group_combo.count() else ""
        # 保留「全部」+ 各分组（未分组也列出来）
        self.group_combo.blockSignals(True)
        self.group_combo.clear()
        self.group_combo.addItem("全部")
        for g in todo.groups(self.store):
            self.group_combo.addItem(g)
        # 未分组条目
        self.group_combo.addItem(_GROUP_NONE_LABEL)
        # 恢复选中
        idx = self.group_combo.findText(current)
        if idx >= 0:
            self.group_combo.setCurrentIndex(idx)
        self.group_combo.blockSignals(False)

    def _refresh_list(self) -> None:
        self.list.clear()
        items = todo.all_todos(self.store)
        filter_group = self._current_group
        shown = 0
        for t in items:
            if filter_group == "全部" or filter_group == "":
                pass  # 全部
            elif filter_group == _GROUP_NONE_LABEL:
                if t.get("group"):
                    continue
            elif t.get("group") != filter_group:
                continue
            shown += 1
            self._append_item(t)
        active = todo.active_count(self.store)
        self.status_label.setText(
            f"共 {len(items)} 条待办，未完成 {active} 条。"
            "（双击条目预览 Markdown）")

    def _append_item(self, t: dict) -> None:
        title = t.get("title", "")
        group = t.get("group") or _GROUP_NONE_LABEL
        time = t.get("time", "")
        done = bool(t.get("done"))
        prefix = "✅ " if done else "○ "
        suffix = f"  · {group}" if group else ""
        if time:
            suffix += f"  · ⏰ {time}"
        label = f"{prefix}{title}{suffix}"
        item = QListWidgetItem(label)
        item.setData(Qt.ItemDataRole.UserRole, t.get("id"))
        if done:
            # 完成条目置灰（用前景色 + 划线）
            from PySide6.QtGui import QFont
            f = item.font()
            f.setStrikeOut(True)
            item.setFont(f)
            item.setForeground(Qt.GlobalColor.gray)
        self.list.addItem(item)

    def _selected_id(self) -> str | None:
        item = self.list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    # -------------------------------------------------------------- 事件
    def _on_group_filter(self, text: str) -> None:
        self._current_group = text
        self._refresh_list()

    def _on_add(self) -> None:
        dialog = _TodoEditDialog(self.theme, self.store, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.reload()
            self._set_status("已新增待办。", ok=True)

    def _on_edit(self) -> None:
        todo_id = self._selected_id()
        if todo_id is None:
            self._set_status("请先选择一条待办。", ok=False)
            return
        target = next((t for t in todo.all_todos(self.store)
                       if t.get("id") == todo_id), None)
        if target is None:
            return
        dialog = _TodoEditDialog(self.theme, self.store, self, target)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.reload()
            self._set_status("已保存修改。", ok=True)

    def _on_toggle_done(self) -> None:
        todo_id = self._selected_id()
        if todo_id is None:
            self._set_status("请先选择一条待办。", ok=False)
            return
        updated = todo.toggle_done(self.store, todo_id)
        if updated is not None:
            self.reload()
            state = "已完成" if updated.get("done") else "已恢复未完成"
            self._set_status(f"已标记：{state}。", ok=True)

    def _on_delete(self) -> None:
        todo_id = self._selected_id()
        if todo_id is None:
            self._set_status("请先选择一条待办。", ok=False)
            return
        target = next((t for t in todo.all_todos(self.store)
                       if t.get("id") == todo_id), None)
        title = target.get("title", "") if target else ""
        ret = QMessageBox.question(
            self, "删除待办", f"确定删除「{title}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return
        todo.delete_todo(self.store, todo_id)
        self.reload()
        self._set_status("已删除待办。", ok=True)

    def _on_view(self, *_args) -> None:
        todo_id = self._selected_id()
        if todo_id is None:
            self._set_status("请先选择一条待办。", ok=False)
            return
        target = next((t for t in todo.all_todos(self.store)
                       if t.get("id") == todo_id), None)
        if target is None:
            return
        _MarkdownViewDialog(self.theme, target, self).exec()

    def _on_new_group(self) -> None:
        from qfluentwidgets import InputDialog
        dialog = InputDialog("新建分组", "请输入分组名称：", self)
        if dialog.exec():
            name = dialog.textValue().strip()
            if name:
                todo.add_group(self.store, name)
                self.reload()
                self._set_status(f"已新建分组「{name}」。", ok=True)

    def _on_delete_group(self) -> None:
        current = self.group_combo.currentText()
        if current in ("", "全部", _GROUP_NONE_LABEL):
            self._set_status("请选择一个自定义分组再删除。", ok=False)
            return
        ret = QMessageBox.question(
            self, "删除分组",
            f"确定删除分组「{current}」吗？其中的待办会归入「未分组」。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return
        todo.delete_group(self.store, current)
        self._current_group = "全部"
        self.reload()
        self._set_status(f"已删除分组「{current}」。", ok=True)

    def _set_status(self, text: str, ok: bool = True) -> None:
        self.status_label.setText(text)
        self.status_label.setObjectName("status-ok" if ok else "status-err")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    # -------------------------------------------------------------- 生命周期
    def set_theme(self, palette) -> None:
        self.theme = palette

    def shutdown(self) -> None:
        pass


class _TodoEditDialog(QDialog):
    """新增 / 编辑待办对话框。"""

    def __init__(self, theme, store, parent, todo_item: dict | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._todo = todo_item
        self.setWindowTitle("编辑待办" if todo_item else "新增待办")
        self.resize(520, 460)
        self._build_ui()
        if todo_item:
            self._fill(todo_item)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("待办标题（必填）")
        form.addRow("标题", self.title_edit)

        self.group_combo = QComboBox()
        self.group_combo.setEditable(True)
        self.group_combo.addItem(_GROUP_NONE_LABEL, userData="")
        for g in todo.groups(self.store):
            self.group_combo.addItem(g, userData=g)
        form.addRow("分组", self.group_combo)

        self.time_edit = QDateTimeEdit()
        self.time_edit.setCalendarPopup(True)
        self.time_edit.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.time_edit.setDateTime(QDateTime.currentDateTime())
        form.addRow("截止时间", self.time_edit)

        self.no_time_check = QCheckBox("不设置截止时间")
        self.no_time_check.toggled.connect(self._on_no_time_toggled)
        form.addRow("", self.no_time_check)

        layout.addLayout(form)

        content_label = QLabel("内容（支持 Markdown）")
        content_label.setObjectName("caption")
        layout.addWidget(content_label)

        self.content_edit = QTextEdit()
        self.content_edit.setObjectName("io")
        self.content_edit.setPlaceholderText(
            "在此输入待办内容，支持 Markdown 语法（标题 / 列表 / 表格 / 代码块…）")
        layout.addWidget(self.content_edit, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("ghbtn")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("保存")
        save_btn.setObjectName("ghbtn-primary")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _fill(self, t: dict) -> None:
        self.title_edit.setText(t.get("title", ""))
        self.content_edit.setPlainText(t.get("content", ""))
        g = t.get("group", "")
        idx = self.group_combo.findData(g)
        if idx < 0:
            # 不在下拉里（可能是未分组或已被删），用文本兜底
            self.group_combo.setEditText(g or _GROUP_NONE_LABEL)
        else:
            self.group_combo.setCurrentIndex(idx)
        # 时间：空表示未设置，勾选「不设置截止时间」
        time_text = str(t.get("time", "") or "").strip()
        if time_text:
            dt = QDateTime.fromString(time_text, "yyyy-MM-dd HH:mm")
            if dt.isValid():
                self.time_edit.setDateTime(dt)
                self.no_time_check.setChecked(False)
                return
        self.no_time_check.setChecked(True)

    def _on_no_time_toggled(self, checked: bool) -> None:
        self.time_edit.setEnabled(not checked)

    def _on_save(self) -> None:
        title = self.title_edit.text().strip()
        if not title:
            QMessageBox.warning(self, "提示", "标题不能为空。")
            return
        content = self.content_edit.toPlainText()
        group = self.group_combo.currentText().strip()
        if group == _GROUP_NONE_LABEL:
            group = ""
        # 时间：勾选「不设置截止时间」则存空，否则存轮盘选定的日期时间
        if self.no_time_check.isChecked():
            time = ""
        else:
            time = self.time_edit.dateTime().toString("yyyy-MM-dd HH:mm")

        if self._todo is None:
            todo.add_todo(self.store, title, content, group, time)
        else:
            todo.update_todo(
                self.store, self._todo.get("id"),
                title=title, content=content, group=group, time=time)
        self.accept()


class _MarkdownViewDialog(QDialog):
    """Markdown 内容预览弹窗（居中）。"""

    def __init__(self, theme, todo_item: dict, parent=None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.setWindowTitle(todo_item.get("title", "待办内容"))
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        meta = QLabel()
        meta.setObjectName("caption")
        meta_text = todo_item.get("time", "")
        if todo_item.get("group"):
            meta_text = (f"分组：{todo_item['group']}"
                         + (f"　·　⏰ {meta_text}" if meta_text else ""))
        elif meta_text:
            meta_text = f"⏰ {meta_text}"
        meta.setText(meta_text if meta_text else "")
        meta.setVisible(bool(meta_text))
        layout.addWidget(meta)

        content = todo_item.get("content", "")
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setHtml(render_markdown(content)
                          if content.strip() else "<i>（无内容）</i>")
        layout.addWidget(self.text, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("ghbtn")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)
