# -*- coding: utf-8 -*-
"""结果表格的通用「复制 / 导出」工具。

Web 系工具（子域名爆破、端口扫描、指纹识别……）的结果大多落在
``QTableWidget`` 里，过去各页各自实现复制、有的连复制都没有，导致用户跑完
一轮扫描后结果关掉页面就没了。本模块把这些能力收敛成一组**无状态函数**，
任何持有 ``QTableWidget`` 的页面都能一行接入：

    from app.widgets import table_export

    # 复制：全表 / 仅选中行
    n = table_export.copy_table(self.table, selected_only=False)

    # 导出：弹保存对话框，CSV（Excel 友好）+ TXT 两种格式
    ok, msg = table_export.export_table(self.table, self, "example_com")

约定
----
- CSV 使用 ``utf-8-sig``（带 BOM），Excel 直接双击打开中文不乱码；
- TXT 用制表符分列、UTF-8，方便直接粘进报告；
- 单元格为空时输出空串，不写入 ``None``；
- 默认目录复用 :func:`lib.watermark.resolve_output_dir` 的项目约定，
  调用方可传 ``store``（读 ``watermark.output_dir``）覆盖；
- 所有函数只做「读表格 + 写剪贴板/文件」，不碰页面业务状态，也不抛 UI 异常，
  失败以 ``(False, 原因)`` 返回，由调用方决定如何提示。
"""

from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QTableWidget


def _headers(table: QTableWidget) -> list[str]:
    out: list[str] = []
    for col in range(table.columnCount()):
        item = table.horizontalHeaderItem(col)
        out.append(item.text() if item is not None else f"列{col + 1}")
    return out


def _cell(table: QTableWidget, row: int, col: int) -> str:
    item = table.item(row, col)
    return item.text() if item is not None else ""


def table_rows(table: QTableWidget, *, selected_only: bool = False) -> list[list[str]]:
    """把表格读成二维字符串列表。

    ``selected_only=True`` 时只取有选中单元格的行（按行号去重、保持表内顺序）。
    """
    if table.rowCount() == 0:
        return []
    if selected_only:
        rows = sorted({idx.row() for idx in table.selectedIndexes()})
    else:
        rows = list(range(table.rowCount()))
    return [[_cell(table, r, c) for c in range(table.columnCount())] for r in rows]


def copy_table(table: QTableWidget, *, selected_only: bool = False,
               include_header: bool = False) -> int:
    """复制表格到剪贴板，返回复制的行数（0 表示无可复制内容）。

    列之间用制表符分隔，行之间用换行分隔——可直接粘进 Excel / 表格软件。
    """
    rows = table_rows(table, selected_only=selected_only)
    if not rows:
        return 0
    lines: list[str] = []
    if include_header:
        lines.append("\t".join(_headers(table)))
    lines.extend("\t".join(row) for row in rows)
    QGuiApplication.clipboard().setText("\n".join(lines))
    return len(rows)


def _default_dir(store=None) -> Path:
    try:
        from lib import watermark
        raw = ""
        if store is not None:
            cfg = store.get("watermark", default={}) or {}
            raw = str(cfg.get("output_dir") or "")
        return watermark.resolve_output_dir(raw)
    except Exception:  # noqa: BLE001  输出目录解析失败时退回项目根/output
        return Path.cwd() / "output"


def export_table(table: QTableWidget, parent, default_name: str,
                 *, store=None, selected_only: bool = False) -> tuple[bool, str]:
    """弹出保存对话框并把表格导出为 CSV / TXT。

    返回 ``(是否成功, 提示文本)``。取消返回 ``(False, "")``；
    无数据返回 ``(False, "没有可导出的结果…")``。
    """
    rows = table_rows(table, selected_only=selected_only)
    if not rows:
        return False, "没有可导出的结果，请先执行扫描。"

    out_dir = _default_dir(store)
    out_dir.mkdir(parents=True, exist_ok=True)
    default_path = str(out_dir / f"{default_name}.csv")
    path, chosen_filter = QFileDialog.getSaveFileName(
        parent, "导出结果", default_path,
        "CSV 表格 (*.csv);;文本文件 (*.txt)",
    )
    if not path:
        return False, ""

    headers = _headers(table)
    is_csv = chosen_filter.startswith("CSV") or path.lower().endswith(".csv")
    try:
        if is_csv:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh)
                writer.writerow(headers)
                writer.writerows(rows)
        else:
            lines = ["\t".join(headers)]
            lines.extend("\t".join(row) for row in rows)
            Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        return False, f"导出失败：{exc}"
    return True, f"已导出 {len(rows)} 条结果：{path}"
