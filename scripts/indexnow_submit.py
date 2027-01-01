#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""向 IndexNow 提交 CFergo 宣传页 URL。

IndexNow 要求：
- 在站点根目录托管 UTF-8 的 {key}.txt 文件，内容就是 key；
- key 为 8~128 位，只包含 a-z A-Z 0-9 和 -
- 提交 JSON 到 api.indexnow.org/indexnow。

用法：
    python scripts/indexnow_submit.py
    python scripts/indexnow_submit.py https://bots.lvlv.asia/downloads/...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "site"
HOST = "bots.lvlv.asia"
KEY = "7d026415f2fd9bf726ab4b59f59ad390"
ENDPOINT = "https://api.indexnow.org/indexnow"
DEFAULT_URLS = [
    "https://bots.lvlv.asia/",
    "https://bots.lvlv.asia/readme/",
    "https://bots.lvlv.asia/timeline/",
    "https://bots.lvlv.asia/sitemap/",
    "https://bots.lvlv.asia/downloads/CFergo-1.1.0-win-x64.zip",
]


def main(argv: list[str]) -> int:
    key_file = SITE_DIR / f"{KEY}.txt"
    if not key_file.is_file() or key_file.read_text(encoding="utf-8").strip() != KEY:
        print(f"key 文件缺失或内容不一致：{key_file}", file=sys.stderr)
        return 2
    urls = argv or DEFAULT_URLS
    payload = {
        "host": HOST,
        "key": KEY,
        "keyLocation": f"https://{HOST}/{KEY}.txt",
        "urlList": urls,
    }
    print("提交:", json.dumps(payload, ensure_ascii=False))
    response = requests.post(ENDPOINT, json=payload, timeout=30)
    print("HTTP", response.status_code, response.text[:500])
    return 0 if response.status_code in (200, 202) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
