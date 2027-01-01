# -*- coding: utf-8 -*-
"""启动 ASCII 艺术字测试。"""

from __future__ import annotations

import io

from app.banner import BANNER, banner_text, print_banner


def test_banner_is_ascii_art():
    assert banner_text() == BANNER
    assert len(BANNER.splitlines()) >= 5
    assert BANNER.isascii()
    assert "____" in BANNER


def test_print_banner_writes_to_stream():
    stream = io.StringIO()
    print_banner(stream)
    assert BANNER in stream.getvalue()


def test_print_banner_tolerates_broken_stream():
    class _Broken:
        def write(self, _text):
            raise OSError("closed")

    print_banner(_Broken())  # 不应抛异常
