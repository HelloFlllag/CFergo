#!/usr/bin/env python
from __future__ import annotations

import importlib
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
_MCP_DIR = _PROJECT_ROOT / "mcp"


for _path in (str(_PROJECT_ROOT), str(_MCP_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# 模块名以数字开头，只能动态导入。
main = importlib.import_module("28zenro_mcp.cli").main

if __name__ == "__main__":
    raise SystemExit(main())
