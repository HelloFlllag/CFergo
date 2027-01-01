# -*- coding: utf-8 -*-
"""启动时输出的 CFergo ASCII 艺术字。"""

from __future__ import annotations

import sys

_RAW_BANNER = r"""
  ____ _____                    
 / ___|  ___|__ _ __ __ _  ___  
| |   | |_ / _ \ '__/ _` |/ _ \ 
| |___|  _|  __/ | | (_| | (_) |
 \____|_|  \___|_|  \__, |\___/ 
                    |___/       
"""

BANNER = "\n".join(line.rstrip() for line in _RAW_BANNER.strip("\n").splitlines())


def banner_text() -> str:
    """返回 CFergo ASCII 艺术字（不含首尾换行）。"""
    return BANNER


def print_banner(stream=None) -> None:
    """输出艺术字到指定流（默认 stdout）；无控制台 / 编码异常时静默跳过。"""
    out = sys.stdout if stream is None else stream
    if out is None:
        return
    try:
        out.write("\n" + BANNER + "\n")
        out.flush()
    except (AttributeError, OSError, ValueError):
        pass
