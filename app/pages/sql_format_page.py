# -*- coding: utf-8 -*-
"""SQL 语句格式化工具页（独立页面，挂在「字符串工具」分类下）。

三个功能收拢到一个页面：

- **格式化**：粘贴 SQL → 按语义美化（关键字大写、子句换行、逗号换行、
  括号对齐、字符串 / 注释整体保留），可选缩进空格数；
- **压缩**：去掉多余空白与换行，输出紧凑单行 SQL（保留语义必需空格）；
- **关键字提示**：列出本工具识别 / 规范化大写的关键字分类，方便了解规则。

纯逻辑全部委托 :mod:`lib.sql_formatter`（本页不含任何格式化代码）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.widgets.no_wheel import NoWheelComboBox
from app.widgets.sql_highlighter import SqlHighlighter
from lib import sql_formatter


def _make_status_label() -> QLabel:
    label = QLabel("")
    label.setObjectName("status-info")
    label.setWordWrap(True)
    return label


def _set_status(label: QLabel, ok: bool | None, text: str) -> None:
    """统一状态行渲染：``None`` 灰色、``True`` 绿色、``False`` 红色。"""
    label.setObjectName(
        "status-info" if ok is None else ("status-ok" if ok else "status-err"))
    label.setText(text)
    label.style().unpolish(label)
    label.style().polish(label)


def _make_io_area(readonly: bool = False, min_height: int = 120) -> QPlainTextEdit:
    area = QPlainTextEdit()
    area.setObjectName("io")
    area.setReadOnly(readonly)
    area.setMinimumHeight(min_height)
    return area


def _section(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("section")
    return label


def _copy(text: str) -> None:
    if text:
        QApplication.clipboard().setText(text)


class SqlFormatPage(QWidget):
    """SQL 语句格式化独立工具页：格式化 / 压缩 / 关键字提示三个标签。"""

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._build()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_format_tab(), "格式化 / 压缩")
        self.tabs.addTab(self._build_keywords_tab(), "关键字规则")
        layout.addWidget(self.tabs, stretch=1)

    # ---- Tab 1：格式化 / 压缩 ---------------------------------------------
    def _build_format_tab(self) -> QWidget:
        tab = QWidget()
        body = QVBoxLayout(tab)
        body.setContentsMargins(8, 14, 8, 8)
        body.setSpacing(10)

        # 顶部：缩进选择 + 按钮
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(_section("缩进"))
        self.indent_combo = NoWheelComboBox()
        for n in (2, 4, 8):
            self.indent_combo.addItem(f"{n} 空格", n)
        self.indent_combo.setMinimumWidth(120)
        top.addWidget(self.indent_combo)
        top.addSpacing(16)

        self.format_btn = QPushButton("格式化")
        self.format_btn.setObjectName("ghbtn-primary")
        self.format_btn.clicked.connect(self._do_format)
        top.addWidget(self.format_btn)

        self.minify_btn = QPushButton("压缩")
        self.minify_btn.setObjectName("ghbtn")
        self.minify_btn.clicked.connect(self._do_minify)
        top.addWidget(self.minify_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("ghbtn")
        self.clear_btn.clicked.connect(self._do_clear)
        top.addWidget(self.clear_btn)

        self.copy_btn = QPushButton("复制结果")
        self.copy_btn.setObjectName("ghbtn")
        self.copy_btn.clicked.connect(lambda: _copy(self.out.toPlainText()))
        top.addStretch(1)
        top.addWidget(self.copy_btn)
        body.addLayout(top)

        # 输入 / 输出双区
        body.addWidget(_section("输入 SQL"))
        self.input = _make_io_area(min_height=140)
        self.input.setPlaceholderText(
            "在此粘贴 SQL 语句…\n"
            "支持 SELECT / INSERT / UPDATE / DELETE / CREATE 等，"
            "字符串、注释、引号标识符整体保留")
        body.addWidget(self.input)

        # 输入框实时语法高亮
        self._highlighter = SqlHighlighter(self.input.document())

        body.addWidget(_section("输出"))
        self.out = _make_io_area(readonly=True, min_height=160)
        self.out.setPlaceholderText("格式化 / 压缩结果在此显示…")
        body.addWidget(self.out)

        self.status = _make_status_label()
        body.addWidget(self.status)

        return tab

    # ---- Tab 2：关键字规则 -----------------------------------------------
    def _build_keywords_tab(self) -> QWidget:
        tab = QWidget()
        body = QVBoxLayout(tab)
        body.setContentsMargins(8, 14, 8, 8)
        body.setSpacing(8)

        body.addWidget(_section("本工具识别并规范化大写的关键字"))
        info = QPlainTextEdit()
        info.setObjectName("io")
        info.setReadOnly(True)
        info.setMinimumHeight(200)
        cats = sql_formatter.keyword_categories()
        clause = sorted(cats["clause"])
        common = sorted(cats["common"])
        text = (
            "【子句级关键字】格式化时另起一行：\n"
            + "  ".join(clause)
            + "\n\n【常用关键字】格式化时统一转大写：\n"
            + "  ".join(common)
            + "\n\n说明：\n"
            "· 字符串字面量（'…'）、双引号 / 反引号标识符、数字、注释整体保留，"
            "不参与大小写转换；\n"
            "· JOIN 修饰词（LEFT / RIGHT / INNER / OUTER / CROSS / FULL）"
            "与 JOIN 同行；\n"
            "· BY / DESC / ASC / INTO / END 等后缀修饰词紧跟主关键字，不另起一行。"
        )
        info.setPlainText(text)
        body.addWidget(info)
        return tab

    # -------------------------------------------------------------- 动作
    def _do_format(self) -> None:
        source = self.input.toPlainText()
        try:
            result = sql_formatter.format_sql(
                source, indent=int(self.indent_combo.currentData()))
        except sql_formatter.SqlFormatError as exc:
            self.out.clear()
            _set_status(self.status, False, str(exc))
            return
        self.out.setPlainText(result)
        _set_status(self.status, True,
                    f"格式化完成：输出 {len(result)} 个字符。")

    def _do_minify(self) -> None:
        source = self.input.toPlainText()
        try:
            result = sql_formatter.minify_sql(source)
        except sql_formatter.SqlFormatError as exc:
            self.out.clear()
            _set_status(self.status, False, str(exc))
            return
        self.out.setPlainText(result)
        _set_status(self.status, True,
                    f"压缩完成：{len(source)} → {len(result)} 个字符。")

    def _do_clear(self) -> None:
        self.input.clear()
        self.out.clear()
        _set_status(self.status, None, "")

    def shutdown(self) -> None:
        """应用退出时调用：本页无后台线程，保留接口与其他页面对齐。"""
