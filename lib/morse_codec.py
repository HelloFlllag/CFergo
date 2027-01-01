# -*- coding: utf-8 -*-
"""摩斯电码（Morse code）编解码纯逻辑模块。

本模块只做「字符串进、字符串出」的纯计算：不导入 tkinter 等任何 UI 模块，
失败时统一抛 :class:`CodecError`（``ValueError`` 子类），由界面层统一捕获
后加 ``[前缀]`` 展示。

对外接口：
    morse_encrypt(data, word_sep="/", letter_sep=" ")   明文 -> 摩斯电码
    morse_decrypt(data, word_sep="/", letter_sep=" ")   摩斯电码 -> 明文

编码约定：
    - 字母不区分大小写，统一按大写查表；解码输出大写字母；
    - 字母之间用 ``letter_sep``（默认一个空格）分隔；
    - 单词之间用 ``letter_sep + word_sep + letter_sep``（默认 ``" / "``）分隔；
    - 支持 A-Z、0-9 与常用英文标点；不支持的字符直接抛错，避免产生歧义。

解码容忍度：
    - 自动兼容 ``/`` 与 ``|`` 两种单词分隔符；
    - 兼容 Unicode 圆点 / 长横线（``·`` ``•`` ``−`` ``–`` ``—`` 等）；
    - 连续空白、行首行尾空白都会被忽略；
    - 自定义 ``letter_sep`` / ``word_sep`` 时按调用方约定解析。
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 码表
# ---------------------------------------------------------------------------
#: 字符 -> 摩斯码（国际摩斯码 ITU-R M.1677-1）
MORSE_TABLE: dict[str, str] = {
    # 字母
    "A": ".-",
    "B": "-...",
    "C": "-.-.",
    "D": "-..",
    "E": ".",
    "F": "..-.",
    "G": "--.",
    "H": "....",
    "I": "..",
    "J": ".---",
    "K": "-.-",
    "L": ".-..",
    "M": "--",
    "N": "-.",
    "O": "---",
    "P": ".--.",
    "Q": "--.-",
    "R": ".-.",
    "S": "...",
    "T": "-",
    "U": "..-",
    "V": "...-",
    "W": ".--",
    "X": "-..-",
    "Y": "-.--",
    "Z": "--..",
    # 数字
    "0": "-----",
    "1": ".----",
    "2": "..---",
    "3": "...--",
    "4": "....-",
    "5": ".....",
    "6": "-....",
    "7": "--...",
    "8": "---..",
    "9": "----.",
    # 常用标点
    ".": ".-.-.-",
    ",": "--..--",
    "?": "..--..",
    "'": ".----.",
    "!": "-.-.--",
    "/": "-..-.",
    "(": "-.--.",
    ")": "-.--.-",
    "&": ".-...",
    ":": "---...",
    ";": "-.-.-.",
    "=": "-...-",
    "+": ".-.-.",
    "-": "-....-",
    "_": "..--.-",
    '"': ".-..-.",
    "$": "...-..-",
    "@": ".--.-.",
}

#: 摩斯码 -> 字符（解码用）
MORSE_REVERSE: dict[str, str] = {
    code: char for char, code in MORSE_TABLE.items()
}

#: 编码 / 解码默认分隔符
DEFAULT_WORD_SEP = "/"
DEFAULT_LETTER_SEP = " "

#: 常见等价符号归一化（解码时把视觉上相同的符号统一成 "." / "-"）
_NORMALIZE = str.maketrans({
    "−": "-",   # U+2212 minus sign
    "–": "-",   # en dash
    "—": "-",   # em dash
    "‐": "-",   # hyphen
    "‑": "-",   # non-breaking hyphen
    "－": "-",  # fullwidth hyphen-minus
    "·": ".",   # middle dot
    "•": ".",   # bullet
    "．": ".",  # fullwidth full stop
    "。": ".",  # ideographic full stop
})

#: 解码时识别的单词分隔符（不区分调用方配置，``/`` 与 ``|`` 总是兼容）
_WORD_SEP_RE = re.compile(r"\s*[/|]\s*")


class CodecError(ValueError):
    """摩斯电码编解码失败时抛出的统一异常，便于界面层统一捕获并展示提示。"""


def _check_input(data, action: str) -> str:
    """校验输入必须是字符串且非空，返回去首尾空白后的内容。"""
    if not isinstance(data, str):
        raise CodecError(
            f"{action}失败：输入必须是字符串，当前类型为 {type(data).__name__}。"
        )
    text = data.strip()
    if not text:
        raise CodecError(f"{action}失败：输入内容为空，请先填写待处理的数据。")
    return text


def _check_separator(value, name: str, action: str) -> str:
    """校验分隔符必须是非空字符串，且不能与摩斯码符号冲突。"""
    if not isinstance(value, str):
        raise CodecError(f"{action}失败：{name}必须是字符串。")
    if not value:
        raise CodecError(f"{action}失败：{name}不能为空。")
    if action.startswith("摩斯解码"):
        return value
    if "." in value or "-" in value:
        raise CodecError(
            f"{action}失败：{name}不能包含 '.' 或 '-'，否则会与摩斯码混淆。"
        )
    return value


def morse_encrypt(
    data: str,
    word_sep: str = DEFAULT_WORD_SEP,
    letter_sep: str = DEFAULT_LETTER_SEP,
) -> str:
    """摩斯编码：明文 -> 摩斯电码。

    单词之间输出为 ``letter_sep + word_sep + letter_sep``（默认 ``" / "``）。
    例如 ``"SOS"`` -> ``"... --- ..."``，``"HI ALL"`` ->
    ``".... .. / .- .-.. .-.."``。
    """
    action = "摩斯编码"
    text = _check_input(data, action)
    word_sep = _check_separator(word_sep, "单词分隔符", action)
    letter_sep = _check_separator(letter_sep, "字母分隔符", action)

    encoded_words: list[str] = []
    for word in text.split():
        codes: list[str] = []
        for char in word:
            code = MORSE_TABLE.get(char.upper())
            if code is None:
                raise CodecError(
                    f"{action}失败：字符 {char!r} 没有对应的摩斯码"
                    "（仅支持 A-Z、0-9 与常用英文标点）。"
                )
            codes.append(code)
        encoded_words.append(letter_sep.join(codes))

    return f"{letter_sep}{word_sep}{letter_sep}".join(encoded_words)


def morse_decrypt(
    data: str,
    word_sep: str = DEFAULT_WORD_SEP,
    letter_sep: str = DEFAULT_LETTER_SEP,
) -> str:
    """摩斯解码：摩斯电码 -> 明文（输出大写字母）。

    默认按空格切分字母、按 ``/`` 或 ``|`` 切分单词；同时兼容 Unicode
    圆点 / 长横线等视觉等价符号。无法识别的码元会抛 :class:`CodecError`。
    """
    action = "摩斯解码"
    text = _check_input(data, action).translate(_NORMALIZE)
    if not isinstance(word_sep, str) or not word_sep:
        word_sep = DEFAULT_WORD_SEP
    if not isinstance(letter_sep, str) or not letter_sep:
        letter_sep = DEFAULT_LETTER_SEP

    # 自定义字母分隔符（非空白）先统一成空格，后续按空白切分字母。
    if letter_sep.strip():
        text = text.replace(letter_sep, " ")

    # 合并调用方指定的单词分隔符与内置兼容分隔符。
    separators = list(dict.fromkeys(
        sep for sep in (word_sep, "/", "|") if sep
    ))
    pattern = "|".join(re.escape(sep) for sep in separators)
    chunks = re.split(rf"\s*(?:{pattern})\s*", text)

    decoded_words: list[str] = []
    for chunk in chunks:
        letters: list[str] = []
        for token in chunk.split():
            char = MORSE_REVERSE.get(token)
            if char is None:
                raise CodecError(
                    f"{action}失败：无法识别的摩斯码 {token!r}。"
                )
            letters.append(char)
        if letters:
            decoded_words.append("".join(letters))

    if not decoded_words:
        raise CodecError(f"{action}失败：输入中没有可识别的摩斯码。")
    return " ".join(decoded_words)


# 兼容常见命名：encode / decode 作为别名
encode = morse_encrypt
decode = morse_decrypt


__all__ = [
    "DEFAULT_WORD_SEP",
    "DEFAULT_LETTER_SEP",
    "MORSE_TABLE",
    "MORSE_REVERSE",
    "CodecError",
    "morse_encrypt",
    "morse_decrypt",
    "encode",
    "decode",
]
