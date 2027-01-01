# -*- coding: utf-8 -*-
"""SQL 语句格式化纯逻辑模块。

本模块只做「字符串进、字符串出」的纯计算，不导入 PySide6 等任何 UI 模块；
界面文案（关键字分类、占位提示等）作为模块常量随本文件一起提供，界面层直接
引用（与 ``lib.json_tool`` / ``lib.jwt_codec`` 同一约定）。

对外接口：
    format_sql(sql, indent)     -> 按语义美化后的 SQL 文本
    minify_sql(sql)             -> 压缩成单行 SQL（保留必要空格）
    keywords()                  -> 关键字分类字典（供界面做高亮 / 提示）

格式化规则（token 化 + 状态机，无外部依赖）：
    - 关键字按类别决定是否另起一行 / 缩进；
    - 逗号后换行（列清单、SET 等）；
    - 括号内的子句按层级缩进；
    - 字符串字面量、引号标识符、注释、数字整体保留，不拆。
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 一、常量与异常
# ---------------------------------------------------------------------------
#: 关键字分类（用于决定换行 / 缩进策略）
# 子句级关键字：另起一行，且不额外增加缩进
CLAUSE_KEYWORDS: frozenset[str] = frozenset({
    "SELECT", "FROM", "WHERE", "GROUP", "ORDER", "HAVING", "LIMIT",
    "OFFSET", "ASC", "DESC", "INSERT", "INTO", "VALUES", "UPDATE",
    "SET", "DELETE",
    "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS", "OUTER", "ON",
    "UNION", "UNION ALL", "EXCEPT", "INTERSECT", "WITH", "RETURNING",
    "AS", "WHEN", "CASE", "ELSE", "THEN", "END", "AND", "OR", "NOT",
})

#: 常用关键字（用于高亮 / 大小写规范提示）
COMMON_KEYWORDS: frozenset[str] = frozenset({
    "SELECT", "FROM", "WHERE", "INSERT", "UPDATE", "DELETE", "CREATE",
    "DROP", "ALTER", "TABLE", "INDEX", "VIEW", "TRIGGER", "PROCEDURE",
    "FUNCTION", "DATABASE", "SCHEMA", "JOIN", "LEFT", "RIGHT", "INNER",
    "OUTER", "CROSS", "ON", "AS", "AND", "OR", "NOT", "NULL", "IN",
    "EXISTS", "BETWEEN", "LIKE", "IS", "DISTINCT", "ALL", "UNION",
    "GROUP", "BY", "ORDER", "HAVING", "LIMIT", "OFFSET", "VALUES",
    "INTO", "SET", "ASC", "DESC", "PRIMARY", "KEY", "FOREIGN",
    "REFERENCES", "UNIQUE",
    "CHECK", "DEFAULT", "AUTO_INCREMENT", "CASCADE", "RESTRICT",
    "BEGIN", "COMMIT", "ROLLBACK", "TRANSACTION", "CASE", "WHEN",
    "THEN", "ELSE", "END", "CAST", "CONVERT", "COUNT", "SUM", "AVG",
    "MIN", "MAX", "IF", "IFNULL", "COALESCE", "CONCAT", "SUBSTRING",
    "UPPER", "LOWER", "TRIM", "LENGTH", "NOW", "CURRENT_TIMESTAMP",
})

#: 需要在其后换行的「逗号」上下文（列清单等）
_COMMA_BREAK_HINT = "comma"


class SqlFormatError(ValueError):
    """SQL 处理失败时抛出的统一异常，界面层统一捕获并展示提示。"""


# ---------------------------------------------------------------------------
# 二、词法切分（token 化）
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(
    r"""
    (?P<line_comment>--[^\n]*)
    |(?P<block_comment>/\*.*?\*/)
    |(?P<string>'(?:[^'\\]|\\.|'')*'?)
    |(?P<dquote>"(?:[^"\\]|\\.|"")*"?)
    |(?P<backtick>`[^`]*`?)
    |(?P<number>\b\d+(?:\.\d+)?\b)
    |(?P<word>[A-Za-z_][A-Za-z0-9_]*)
    |(?P<op><>|<=|>=|!=|:=|\|\||&&|[-+*/%=<>(),.;])
    |(?P<space>\s+)
    """,
    re.VERBOSE | re.DOTALL,
)


def _tokenize(sql: str) -> list[tuple[str, str]]:
    """把 SQL 切成 ``(类型, 值)`` 列表，字符串 / 注释整体保留。"""
    tokens: list[tuple[str, str]] = []
    pos = 0
    n = len(sql)
    while pos < n:
        m = _TOKEN_RE.match(sql, pos)
        if not m:
            # 无法识别的字符（如中文、其它符号）按单字符吞掉，避免死循环
            tokens.append(("raw", sql[pos]))
            pos += 1
            continue
        kind = m.lastgroup
        tokens.append((kind, m.group()))
        pos = m.end()
    return tokens


def tokenize_with_positions(sql: str) -> list[tuple[str, str, int, int]]:
    """把 SQL 切成 ``(类型, 值, 起始位置, 结束位置)`` 列表。

    供界面语法高亮使用（``QSyntaxHighlighter`` 需要字符位置 / 长度），
    本函数仍属纯计算，不导入任何 UI 模块；位置按 Python 字符串索引（
    Unicode 码点）计算，与 Qt 的字符偏移约定一致。
    """
    tokens: list[tuple[str, str, int, int]] = []
    pos = 0
    n = len(sql)
    while pos < n:
        m = _TOKEN_RE.match(sql, pos)
        if not m:
            tokens.append(("raw", sql[pos], pos, pos + 1))
            pos += 1
            continue
        kind = m.lastgroup
        val = m.group()
        tokens.append((kind, val, m.start(), m.end()))
        pos = m.end()
    return tokens


# ---------------------------------------------------------------------------
# 三、格式化
# ---------------------------------------------------------------------------
def _normalize_upper(word: str) -> str:
    """关键字统一转大写；非关键字原样返回。"""
    return word.upper() if word.upper() in COMMON_KEYWORDS else word


def format_sql(sql: str, indent: int = 2) -> str:
    """按语义美化 SQL。

    Args:
        sql: 原始 SQL 文本（可含换行 / 多余空白）。
        indent: 每级缩进的空格数。

    Returns:
        美化后的 SQL 文本。

    Raises:
        SqlFormatError: 输入为空或非字符串。
    """
    if not isinstance(sql, str):
        raise SqlFormatError(
            f"格式化失败：输入必须是字符串，当前类型为 {type(sql).__name__}。")
    if not sql.strip():
        raise SqlFormatError("格式化失败：输入内容为空，请先粘贴 SQL 语句。")

    step = " " * max(0, int(indent))
    tokens = _tokenize(sql)
    tokens = [(k, v) for k, v in tokens if k != "space"]

    lines: list[str] = []
    cur: list[str] = []  # 当前行已拼接的 token 片段
    prev = ("", "")     # 上一个非空白 token 的 (kind, value)

    def _flush() -> None:
        nonlocal cur
        if cur:
            lines.append("".join(cur))
        cur = []

    JOIN_MODS = {"LEFT", "RIGHT", "INNER", "FULL", "CROSS", "OUTER", "JOIN"}
    # 关键字后紧跟左括号时需要补空格（IN(…、VALUES(…、EXISTS(…）
    KEYWORD_BEFORE_PAREN = {"IN", "VALUES", "EXISTS", "BETWEEN", "LIKE",
                            "IS", "NOT", "AND", "OR", "WHEN", "THEN",
                            "ELSE", "RETURNING", "AS"}

    for kind, val in tokens:
        upper = val.upper() if kind == "word" else ""
        pv = prev[1]

        # 1) 注释
        if kind == "line_comment":
            if cur:
                cur.append(" ")
            cur.append(val.rstrip())
            _flush()
            prev = (kind, val)
            continue
        if kind == "block_comment":
            if cur:
                cur.append(" ")
            cur.append(val)
            prev = (kind, val)
            continue

        # 2) 子句级关键字：另起一行（JOIN 修饰词 / 后缀修饰词除外）
        if kind == "word" and upper in CLAUSE_KEYWORDS and upper not in JOIN_MODS:
            # 后缀修饰词：紧跟上一行，不另起（BY、DESC、ASC、INTO、WHEN、THEN、
            # ELSE、END、ALL、AS 等，出现在主关键字之后）
            if upper in ("BY", "DESC", "ASC", "INTO", "ALL", "END"):
                if cur:
                    cur.append(" ")
                cur.append(_normalize_upper(val))
                prev = (kind, _normalize_upper(val))
                continue
            _flush()
            cur.append(_normalize_upper(val))
            prev = (kind, _normalize_upper(val))
            continue

        # 3) 标点
        if val == ",":
            cur.append(",")
            _flush()
            prev = ("op", ",")
            continue
        if val == ";":
            cur.append(";")
            _flush()
            prev = ("op", ";")
            continue
        if val == ".":
            if cur and cur[-1].endswith(" "):
                cur[-1] = cur[-1].rstrip()
            cur.append(".")
            prev = ("op", ".")
            continue
        if val == "(":
            # 函数名后紧跟不加空格；关键字（IN/VALUES…）后补空格
            if cur and pv.upper() in KEYWORD_BEFORE_PAREN:
                cur.append(" ")
            cur.append("(")
            prev = ("op", "(")
            continue
        if val == ")":
            if cur and cur[-1].endswith(" "):
                cur[-1] = cur[-1].rstrip()
            cur.append(")")
            prev = ("op", ")")
            continue

        # 4) 通配符 / 乘号
        if val == "*":
            # 紧跟 ( 或 . 后不加空格（COUNT(*)、t.*）；跟在关键字/标识符后补空格（SELECT *）
            if cur and pv not in ("(", "."):
                cur.append(" ")
            cur.append("*")
            prev = ("op", "*")
            continue

        # 5) 其它运算符：两侧空格（不加尾随空格，由后续 token 的前导空格决策补）
        if kind == "op":
            if cur and not cur[-1].endswith(" "):
                cur.append(" ")
            cur.append(val)
            prev = ("op", val)
            continue

        # 6) 普通 token（单词 / 字符串 / 数字 / 引号标识符）
        text = _normalize_upper(val) if kind == "word" else val
        # 前导空格：行首 / 前一个是 ( . 时不加；运算符后要加
        if cur and pv not in ("(", "."):
            cur.append(" ")
        cur.append(text)
        prev = (kind, text)

    _flush()
    result = "\n".join(lines).strip()
    return result


def _need_space_before(prev: str, nxt: str) -> bool:
    """判断两个相邻 token 之间是否需要补空格。

    Args:
        prev: 上一个 token 的值（规范化后的字符串，如 ``u``、``IN``、``(``）。
        nxt: 下一个 token 的首字符。
    """
    if not prev:
        return False
    if prev.endswith(("(", ".")):
        return False
    if nxt in ".;,)":
        return False
    if prev == "(":
        return False
    return True


def minify_sql(sql: str) -> str:
    """压缩 SQL：去掉多余空白与换行，输出尽量单行（保留语义必需的间隔）。

    引号内 / 注释内的内容不被破坏。
    """
    if not isinstance(sql, str):
        raise SqlFormatError(
            f"压缩失败：输入必须是字符串，当前类型为 {type(sql).__name__}。")
    if not sql.strip():
        raise SqlFormatError("压缩失败：输入内容为空，请先粘贴 SQL 语句。")

    tokens = _tokenize(sql)
    out: list[str] = []
    prev_kind = ""
    prev_val = ""

    for kind, val in tokens:
        if kind == "space":
            continue
        if kind == "line_comment":
            # 行注释后强制换行（否则会吞掉后面的语句）
            out.append(" ")
            out.append(val.rstrip())
            out.append("\n")
            prev_kind, prev_val = kind, val
            continue
        if kind == "block_comment":
            if out and not out[-1].endswith((" ", "(", ".", ",")):
                out.append(" ")
            out.append(val)
            prev_kind, prev_val = kind, val
            continue

        need = _need_space_before("".join(out[-1:]), val[0]) if out else False
        # 处理运算符两侧空格
        if kind == "op" and val in ("=", "+", "-", "*", "/", "%", "<", ">",
                                     "<=", ">=", "<>", "!="):
            if out and out[-1] != " ":
                out.append(" ")
            out.append(val)
            out.append(" ")
            prev_kind, prev_val = kind, val
            continue

        if need:
            out.append(" ")
        out.append(val)
        prev_kind, prev_val = kind, val

    result = "".join(out)
    # 压缩多余空白
    result = re.sub(r"[ \t]+", " ", result)
    result = re.sub(r" ?\n ?", "\n", result)
    return result.strip()


# ---------------------------------------------------------------------------
# 四、关键字分类（供界面高亮 / 提示）
# ---------------------------------------------------------------------------
def keyword_categories() -> dict[str, frozenset[str]]:
    """返回关键字分类字典，供界面做高亮着色或提示。

    返回形如 ``{"clause": CLAUSE_KEYWORDS, "common": COMMON_KEYWORDS}``。
    """
    return {
        "clause": CLAUSE_KEYWORDS,
        "common": COMMON_KEYWORDS,
    }
