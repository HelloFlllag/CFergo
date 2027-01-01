# -*- coding: utf-8 -*-
"""校验项目各处版本号一致：app、MCP、version_info、ops.json。

用法：
    python scripts/check_version.py

任一处不一致时以非零码退出，供 CI 与发布前检查使用。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _safe_stdio() -> None:
    """强制 stdout/stderr 使用 UTF-8，避免 Windows CI 默认 cp1252 编码报错。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _read_version_from_py(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', text)
    if not match:
        raise SystemExit(f"未在 {path} 中找到 __version__")
    return match.group(1)


def _read_version_info(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    m_ver = re.search(r"filevers=\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)", text)
    m_str = re.search(r"StringStruct\(u'FileVersion',\s*u'([^']+)'\)", text)
    if not m_ver or not m_str:
        raise SystemExit(f"未能在 {path} 中解析版本号")
    ver = ".".join(m_ver.groups()[:3])
    return ver, m_str.group(1)


def _check_spec_datas() -> list[str]:
    """检查每个 PyInstaller spec 的 datas 源路径是否存在。"""
    problems: list[str] = []
    for spec in sorted(ROOT.glob("*.spec")):
        text = spec.read_text(encoding="utf-8")
        for match in re.finditer(r"datas=\[([^\]]*)\]", text):
            for src, _dst in re.findall(r"\(['\"]([^'\"]+)['\"],\s*['\"]([^'\"]+)['\"]\)",
                                        match.group(1)):
                if not (ROOT / src).exists():
                    problems.append(f"{spec.name}: datas 源路径不存在 {src}")
    return problems


def _check_manifest_version(expected: str) -> str:
    """校验 Windows 应用清单版本号与项目版本一致（x.y.z.0）。"""
    path = ROOT / "static" / "CFergo.manifest"
    if not path.exists():
        return ""
    match = re.search(r'version="(\d+)\.(\d+)\.(\d+)\.(\d+)"',
                      path.read_text(encoding="utf-8"))
    if not match:
        return "static/CFergo.manifest: 未找到 version 属性"
    manifest_ver = ".".join(match.groups()[:3])
    if manifest_ver != expected:
        return (f"static/CFergo.manifest: 版本 {manifest_ver} "
                f"与项目版本 {expected} 不一致")
    return ""


def main() -> int:
    _safe_stdio()
    app_ver = _read_version_from_py(ROOT / "app" / "__init__.py")
    mcp_ver = _read_version_from_py(ROOT / "mcp" / "cfergo_mcp" / "__init__.py")
    vi_ver, vi_str = _read_version_info(ROOT / "version_info.txt")
    ops_path = ROOT / "mcp" / "docs" / "ops.json"
    ops_ver = ""
    if ops_path.exists():
        ops_ver = str(json.loads(ops_path.read_text(encoding="utf-8")).get("version", ""))

    expected = app_ver
    checks = {
        "app/__init__.py": app_ver,
        "mcp/cfergo_mcp/__init__.py": mcp_ver,
        "version_info.txt(filevers)": vi_ver,
        "version_info.txt(FileVersion)": vi_str,
        "mcp/docs/ops.json": ops_ver,
    }
    bad = {name: value for name, value in checks.items()
           if not value.startswith(expected)}
    if bad:
        print(f"版本号不一致：期望 {expected}")
        for name, value in checks.items():
            print(f"  {name}: {value or '<缺失>'}")
        return 1
    spec_problems = _check_spec_datas()
    if spec_problems:
        print("打包配置存在无效路径：")
        for problem in spec_problems:
            print(f"  {problem}")
        return 1
    manifest_problem = _check_manifest_version(expected)
    if manifest_problem:
        print(manifest_problem)
        return 1
    print(f"版本号一致：{expected}")
    print("打包配置 datas 路径检查通过")
    print("Windows 应用清单版本检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
