# -*- coding: utf-8 -*-
"""SQL 语法高亮器（QSyntaxHighlighter）。

复用 :mod:`lib.sql_formatter.tokenize_with_positions` 做分词，保证与格式化
逻辑同一套词法规则；本模块只做着色，不含任何格式化 / 压缩代码。

着色规则
--------
- 关键字（子句级 + 常用关键字）：品牌蓝粗体；
- 字符串字面量（'…' / "…"）：绿色；
- 反引号标识符（`…`）：橙色；
- 数字：紫红色；
- 注释（-- / /* */）：灰色斜体；
- 运算符 / 标点：浅灰。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat

from lib import sql_formatter


#: 高亮配色（暗色友好，兼顾亮色主题下的可读性）
_KEYWORD_COLOR = QColor("#2f6fed")      # 品牌蓝
_STRING_COLOR = QColor("#1a9d6b")       # 绿色
_BACKTICK_COLOR = QColor("#e08a1e")     # 橙色
_NUMBER_COLOR = QColor("#b04497")       # 紫红
_COMMENT_COLOR = QColor("#8a8f98")      # 灰色
_OP_COLOR = QColor("#7a7f8a")           # 浅灰


def _make_fmt(color: QColor, *, bold: bool = False,
              italic: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(color)
    if bold:
        fmt.setFontWeight(QFont.Bold)
    if italic:
        fmt.setFontItalic(True)
    return fmt


class SqlHighlighter(QSyntaxHighlighter):
    """对 QPlainTextEdit 的 SQL 文本做实时语法着色。"""

    def __init__(self, document) -> None:
        super().__init__(document)
        self._keyword_fmt = _make_fmt(_KEYWORD_COLOR, bold=True)
        self._string_fmt = _make_fmt(_STRING_COLOR)
        self._backtick_fmt = _make_fmt(_BACKTICK_COLOR)
        self._number_fmt = _make_fmt(_NUMBER_COLOR)
        self._comment_fmt = _make_fmt(_COMMENT_COLOR, italic=True)
        self._op_fmt = _make_fmt(_OP_COLOR)

        self._keyword_set = sql_formatter.COMMON_KEYWORDS

    def highlightBlock(self, text: str) -> None:
        # tokenize_with_positions 基于整段文本位置；这里对单块（block）文本
        # 分词，位置相对 block 起点，与 QSyntaxHighlighter 的 setFormat
        # (start, length, fmt) 语义一致。
        for kind, value, start, end in sql_formatter.tokenize_with_positions(text):
            length = end - start
            if kind == "word" and value.upper() in self._keyword_set:
                self.setFormat(start, length, self._keyword_fmt)
            elif kind in ("string", "dquote"):
                self.setFormat(start, length, self._string_fmt)
            elif kind == "backtick":
                self.setFormat(start, length, self._backtick_fmt)
            elif kind == "number":
                self.setFormat(start, length, self._number_fmt)
            elif kind in ("line_comment", "block_comment"):
                self.setFormat(start, length, self._comment_fmt)
            elif kind == "op":
                self.setFormat(start, length, self._op_fmt)
