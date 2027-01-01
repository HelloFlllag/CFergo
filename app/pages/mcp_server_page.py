# -*- coding: utf-8 -*-
"""MCP 服务状态管理页。

管理 CFergo 的 MCP HTTP（streamable-http）长驻服务：
- 配置监听地址 / 端口（持久化到 store 的 ``mcp_server`` 节）；
- 启动 / 停止 / 重启服务进程（``python mcp/server.py --http``）；
- 实时状态检测（端口是否监听 + 进程是否存活）；
- 实时日志（子进程 stdout / stderr 追加到日志框）；
- 「工具注册」展示全部 ``cn_*`` 工具组与 op 明细，并支持按组启用 / 禁用
  （写入 ``mcp_server.disabled_groups``，服务重启后生效）。

stdio 模式由宿主以子进程方式拉起，不在本页管理范围内。
"""

from __future__ import annotations

import sys
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.widgets.no_wheel import NoWheelSpinBox
from lib import mcp_server_control as msc

#: op 风险等级在表格里的显示文案
_RISK_LABELS = {
    "safe": "safe 纯计算",
    "read": "read 读文件",
    "write": "write 写文件",
    "network": "network 网络",
    "intrusive": "intrusive 主动探测",
    "long": "long 耗时",
}


class McpServerPage(QWidget):
    """MCP HTTP 服务控制面板 + 配置文件预览 / 修改。"""

    #: 子进程后台线程 → 主线程的日志回传信号（线程安全，避免跨线程操作 GUI）
    _log_signal = Signal(str)

    def __init__(self, theme, store, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.store = store
        self._registry: dict | None = None      # 工具注册表摘要（工具注册页）
        self._building_registry = False          # 列表重建期间抑制勾选信号
        self._manager = msc.current_manager()
        # 后台线程日志统一经信号回主线程再写控件
        self._log_signal.connect(self._append_log)
        self._build()

        # 状态刷新定时器（1.5s 轮询一次）
        self._poll = QTimer(self)
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self._refresh_status)
        self._poll.start()

    # -------------------------------------------------------------- 主题
    def set_theme(self, palette) -> None:
        self.theme = palette

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_control_tab(), "服务控制")
        self.tabs.addTab(self._build_tools_tab(), "工具注册")
        self.tabs.addTab(self._build_guest_tab(), "临时密钥")
        self.tabs.addTab(self._build_config_tab(), "配置文件")
        layout.addWidget(self.tabs, stretch=1)

        self._update_endpoint()
        self._refresh_status()
        self._load_config()
        self._load_guest_policy()

    # -- 标签页 1：服务控制 -------------------------------------------------
    def _build_control_tab(self) -> QWidget:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(12)

        # -- 配置区 --
        cfg = self.store.get("mcp_server", default={}) or {}
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)

        self.host_edit = QLineEdit(str(cfg.get("host", msc.DEFAULT_HOST)))
        form.addRow("监听地址", self.host_edit)

        self.port_spin = NoWheelSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(cfg.get("port", msc.DEFAULT_PORT)))
        form.addRow("监听端口", self.port_spin)

        self.endpoint_label = QLabel("")
        self.endpoint_label.setObjectName("caption")
        form.addRow("端点", self.endpoint_label)
        layout.addLayout(form)

        # -- 控制按钮 --
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.start_btn = QPushButton("启动")
        self.start_btn.setObjectName("ghbtn-primary")
        self.start_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setObjectName("ghbtn-danger")
        self.stop_btn.clicked.connect(self._stop)
        self.restart_btn = QPushButton("重启")
        self.restart_btn.setObjectName("ghbtn")
        self.restart_btn.clicked.connect(self._restart)
        self.refresh_btn = QPushButton("刷新状态")
        self.refresh_btn.setObjectName("ghbtn")
        self.refresh_btn.clicked.connect(self._refresh_status)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addWidget(self.restart_btn)
        buttons.addWidget(self.refresh_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        # -- 状态 --
        self.status_label = QLabel("就绪。")
        self.status_label.setObjectName("status-info")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        # -- 活跃连接 --
        sessions_label = QLabel("活跃连接")
        sessions_label.setObjectName("section")
        layout.addWidget(sessions_label)
        self.sessions_summary = QLabel("服务未启动，暂无连接信息。")
        self.sessions_summary.setObjectName("caption")
        self.sessions_summary.setWordWrap(True)
        layout.addWidget(self.sessions_summary)
        self.sessions_table = QTableWidget(0, 5)
        self.sessions_table.setHorizontalHeaderLabels(
            ("session_id", "来源", "User-Agent", "最近活跃", "操作"))
        self.sessions_table.verticalHeader().setVisible(False)
        self.sessions_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.sessions_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        sheader = self.sessions_table.horizontalHeader()
        sheader.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.sessions_table.setColumnWidth(0, 240)
        self.sessions_table.setColumnWidth(1, 150)
        self.sessions_table.setColumnWidth(2, 240)
        sheader.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        sheader.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.sessions_table.setColumnWidth(4, 70)
        self.sessions_table.verticalHeader().setDefaultSectionSize(24)
        layout.addWidget(self.sessions_table, 1)

        # -- 调用轨迹 --
        traces_label = QLabel("调用轨迹（最近 50 次工具调用）")
        traces_label.setObjectName("section")
        layout.addWidget(traces_label)
        self.traces_summary = QLabel("服务未启动，暂无调用轨迹。")
        self.traces_summary.setObjectName("caption")
        self.traces_summary.setWordWrap(True)
        layout.addWidget(self.traces_summary)
        self.traces_table = QTableWidget(0, 7)
        self.traces_table.setHorizontalHeaderLabels(
            ("时间", "调用者", "工具", "op", "结果", "耗时(ms)", "参数摘要"))
        self.traces_table.verticalHeader().setVisible(False)
        self.traces_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.traces_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        theader = self.traces_table.horizontalHeader()
        theader.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.traces_table.setColumnWidth(0, 140)
        self.traces_table.setColumnWidth(1, 170)
        self.traces_table.setColumnWidth(2, 100)
        self.traces_table.setColumnWidth(3, 140)
        self.traces_table.setColumnWidth(4, 120)
        self.traces_table.setColumnWidth(5, 80)
        theader.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.traces_table.verticalHeader().setDefaultSectionSize(24)
        layout.addWidget(self.traces_table, 1)

        # -- 鉴权密钥池 --
        auth_label = QLabel("鉴权密钥池（Bearer Token · 命中任意一把即通过）")
        auth_label.setObjectName("section")
        layout.addWidget(auth_label)
        self.auth_status = QLabel("")
        self.auth_status.setObjectName("caption")
        self.auth_status.setWordWrap(True)
        layout.addWidget(self.auth_status)
        self.auth_list = QListWidget()
        self.auth_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self.auth_list.setMaximumHeight(110)
        self.auth_list.setToolTip("已启用的密钥（脱敏显示）；选中后可删除。")
        layout.addWidget(self.auth_list)
        auth_row = QHBoxLayout()
        auth_row.setSpacing(8)
        add_key_btn = QPushButton("新增密钥")
        add_key_btn.setObjectName("ghbtn")
        add_key_btn.setToolTip("生成一把随机密钥加入池中；HTTP 服务重启后生效。")
        add_key_btn.clicked.connect(self._generate_token)
        auth_row.addWidget(add_key_btn)
        del_key_btn = QPushButton("删除选中")
        del_key_btn.setObjectName("ghbtn")
        del_key_btn.setToolTip("从池中删除选中的密钥（可多选）。")
        del_key_btn.clicked.connect(self._delete_selected_tokens)
        auth_row.addWidget(del_key_btn)
        clear_key_btn = QPushButton("清空密钥池")
        clear_key_btn.setObjectName("ghbtn")
        clear_key_btn.setToolTip("清空后 HTTP 服务不再鉴权（仅建议本地回环使用）。")
        clear_key_btn.clicked.connect(self._clear_token)
        auth_row.addWidget(clear_key_btn)
        auth_row.addStretch(1)
        layout.addLayout(auth_row)
        self._refresh_auth_status()

        # -- 日志 --
        log_label = QLabel("服务日志")
        log_label.setObjectName("section")
        layout.addWidget(log_label)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("io")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        layout.addWidget(self.log_view, stretch=2)
        return host

    # ------------------------------------------------------------- 工具注册
    def _build_tools_tab(self) -> QWidget:
        """「工具注册」：展示 MCP 全部 ``cn_*`` 工具组与其 op，按组启停。"""
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(10)

        # -- 汇总 + 刷新 --
        top = QHBoxLayout()
        top.setSpacing(8)
        self.registry_summary = QLabel("工具注册表加载中…")
        self.registry_summary.setObjectName("caption")
        self.registry_summary.setWordWrap(True)
        top.addWidget(self.registry_summary, 1)
        reload_btn = QPushButton("重新加载")
        reload_btn.setObjectName("ghbtn")
        reload_btn.clicked.connect(self._reload_registry)
        top.addWidget(reload_btn)
        layout.addLayout(top)

        # -- 左：工具组列表；右：选中组的 op 表 --
        left_label = QLabel("工具组（勾选 = 注册，取消 = 禁用；cn_help 固定注册）")
        left_label.setObjectName("section")
        self.group_list = QListWidget()
        self.group_list.setSelectionMode(
            QListWidget.SelectionMode.SingleSelection)
        self._building_registry = False
        self.group_list.itemChanged.connect(self._on_group_item_changed)
        self.group_list.currentItemChanged.connect(
            lambda _c, _p: self._show_group_ops())

        right_label = QLabel("工具组 op 明细")
        right_label.setObjectName("section")
        self.group_title = QLabel("")
        self.group_title.setObjectName("title")
        self.group_summary = QLabel("")
        self.group_summary.setObjectName("caption")
        self.group_summary.setWordWrap(True)
        self.ops_table = QTableWidget(0, 4)
        self.ops_table.setHorizontalHeaderLabels(
            ("op", "风险", "返回", "说明"))
        self.ops_table.verticalHeader().setVisible(False)
        self.ops_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.ops_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.ops_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.ops_table.setColumnWidth(0, 220)
        self.ops_table.setColumnWidth(1, 130)
        self.ops_table.setColumnWidth(2, 260)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.ops_table.verticalHeader().setDefaultSectionSize(26)

        body = QHBoxLayout()
        body.setSpacing(12)
        left_col = QVBoxLayout()
        left_col.setSpacing(6)
        left_col.addWidget(left_label)
        left_col.addWidget(self.group_list, 1)
        right_col = QVBoxLayout()
        right_col.setSpacing(6)
        right_col.addWidget(right_label)
        right_col.addWidget(self.group_title)
        right_col.addWidget(self.group_summary)
        right_col.addWidget(self.ops_table, 1)
        body.addLayout(left_col, 2)
        body.addLayout(right_col, 3)
        layout.addLayout(body, 1)

        # -- 保存 --
        actions = QHBoxLayout()
        actions.setSpacing(8)
        save_btn = QPushButton("保存注册配置")
        save_btn.setObjectName("ghbtn-primary")
        save_btn.clicked.connect(self._save_registry)
        actions.addWidget(save_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.tools_status_label = QLabel("")
        self.tools_status_label.setObjectName("status-info")
        self.tools_status_label.setWordWrap(True)
        layout.addWidget(self.tools_status_label)

        self._reload_registry()
        return host

    # -- 注册表加载 / 展示 -------------------------------------------------
    def _reload_registry(self) -> None:
        """加载（或重载）工具注册表并同步到列表与保存状态。"""
        try:
            summary = msc.registry_summary()
        except Exception as exc:  # noqa: BLE001  mcp/ 子项目缺失时降级
            self.registry_summary.setText(
                f"工具注册表加载失败：{type(exc).__name__}: {exc}"
                "　—— 请确认 mcp/ 目录存在后点「重新加载」。")
            self.registry_summary.setObjectName("status-err")
            self.registry_summary.style().unpolish(self.registry_summary)
            self.registry_summary.style().polish(self.registry_summary)
            return

        self._registry = summary
        groups = summary.get("groups") or []
        disabled = set(msc.load_disabled_groups(self.store))

        self._building_registry = True
        try:
            self.group_list.clear()
            for group in groups:
                name = group["name"]
                item = QListWidgetItem(
                    f"{name}　·　{group['op_count']} op　{group['title']}")
                item.setData(Qt.ItemDataRole.UserRole, name)
                flags = item.flags()
                if name in msc.ALWAYS_ON_GROUPS:
                    item.setText(
                        f"{name}　·　{group['op_count']} op　"
                        f"{group['title']}（固定注册）")
                    item.setFlags(flags & ~Qt.ItemFlag.ItemIsUserCheckable)
                else:
                    item.setCheckState(
                        Qt.CheckState.Unchecked if name in disabled
                        else Qt.CheckState.Checked)
                    item.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable)
                item.setToolTip(group.get("summary", ""))
                self.group_list.addItem(item)
        finally:
            self._building_registry = False

        import_errors = summary.get("import_errors")
        extra = ""
        if import_errors:
            extra += f"　·　{len(import_errors)} 个模块加载失败"
        self.registry_summary.setText(
            f"{len(groups)} 个工具组 / {summary.get('total_ops', 0)} 个 op，"
            f"当前禁用 {len(disabled)} 组{extra}"
            f"　——　保存后需重启 MCP 服务生效。")
        self.registry_summary.setObjectName("caption")
        self.registry_summary.style().unpolish(self.registry_summary)
        self.registry_summary.style().polish(self.registry_summary)

        self.group_list.setCurrentRow(0)
        self._show_group_ops()

    def _on_group_item_changed(self, item: QListWidgetItem) -> None:
        """勾选变化：锁定 ``cn_help`` 并同步汇总行禁用计数。"""
        if self._building_registry:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if name in msc.ALWAYS_ON_GROUPS:
            self.tools_status_label.setText(
                "cn_help 是宿主的工具发现入口，固定注册，不可禁用。")
        registry = getattr(self, "_registry", None) or {}
        disabled = self._current_disabled()
        self.registry_summary.setText(
            f"{self.group_list.count()} 个工具组 / "
            f"{registry.get('total_ops', 0)} 个 op，"
            f"未保存的禁用名单为 {len(disabled)} 组　——　"
            "记得点「保存注册配置」生效。")

    def _current_disabled(self) -> list[str]:
        """按当前勾选状态收集被禁用（未勾选）的工具组名。"""
        out: list[str] = []
        for i in range(self.group_list.count()):
            item = self.group_list.item(i)
            if item is None:
                continue
            name = item.data(Qt.ItemDataRole.UserRole)
            if name in msc.ALWAYS_ON_GROUPS:
                continue
            if item.checkState() != Qt.CheckState.Checked:
                out.append(name)
        return out

    def _is_checked_row(self, row: int) -> bool:
        """该行是否视为已注册（固定注册组恒为真；其余看勾选态）。"""
        item = self.group_list.item(row)
        if item is None:
            return False
        if item.data(Qt.ItemDataRole.UserRole) in msc.ALWAYS_ON_GROUPS:
            return True
        return item.checkState() == Qt.CheckState.Checked

    def _selected_group(self) -> dict | None:
        """当前选中工具组的注册表条目（保存在 item UserRole 里）。"""
        item = self.group_list.currentItem()
        if item is None:
            return None
        name = item.data(Qt.ItemDataRole.UserRole)
        for group in getattr(self, "_registry", {}).get("groups", []):
            if group["name"] == name:
                return group
        return None

    def _show_group_ops(self) -> None:
        """把选中工具组的 op 明细填进表格。"""
        group = self._selected_group()
        if group is None:
            self.group_title.setText("")
            self.group_summary.setText("")
            self.ops_table.setRowCount(0)
            return
        self.group_title.setText(
            f"{group['name']}　{group.get('title', '')}")
        risks = "、".join(_RISK_LABELS.get(r, r) for r in group.get("risks", []))
        self.group_summary.setText(
            f"{group.get('summary', '')}\n风险等级：{risks}")
        self.ops_table.setRowCount(0)
        for op in group.get("ops", []):
            row = self.ops_table.rowCount()
            self.ops_table.insertRow(row)
            self.ops_table.setItem(
                row, 0, QTableWidgetItem(op["name"]))
            self.ops_table.setItem(
                row, 1, QTableWidgetItem(_RISK_LABELS.get(op["risk"], op["risk"])))
            self.ops_table.setItem(
                row, 2, QTableWidgetItem(op.get("returns", "")))
            summary_item = QTableWidgetItem(op.get("summary", ""))
            summary_item.setToolTip(op.get("summary", ""))
            self.ops_table.setItem(row, 3, summary_item)

    def _save_registry(self) -> None:
        """把禁用名单写入共享配置并提示重启服务生效。"""
        disabled = [self.group_list.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.group_list.count())
                    if not self._is_checked_row(i)]
        try:
            self.store.load()
            msc.save_disabled_groups(self.store, disabled)
        except OSError as exc:
            self.tools_status_label.setText(f"保存失败：{exc}")
            return
        total = self.group_list.count()
        self.tools_status_label.setText(
            f"已保存：注册 {total - len(disabled)} 组 / 禁用 {len(disabled)} 组"
            f"（禁用：{'、'.join(disabled) if disabled else '无'}）。")
        # 同步汇总行的禁用计数
        self.registry_summary.setText(
            f"{total} 个工具组 / {(self._registry or {}).get('total_ops', 0)} 个 op，"
            f"当前禁用 {len(disabled)} 组。")
        self._apply_config_change("工具注册配置已保存")

    # -- 标签页：游客 / 临时密钥 -------------------------------------------
    def _build_guest_tab(self) -> QWidget:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(10)

        self.guest_summary = QLabel("")
        self.guest_summary.setObjectName("caption")
        self.guest_summary.setWordWrap(True)
        layout.addWidget(self.guest_summary)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        self.guest_enabled_check = QCheckBox(
            "允许游客自助生成密钥（POST /__guest/keys 或 Web 后台 /guest 页面）")
        form.addRow("游客自助", self.guest_enabled_check)
        self.guest_allow_all_check = QCheckBox(
            "允许全部工具（*，一次性放开所有已启用的 MCP 工具）")
        self.guest_allow_all_check.toggled.connect(
            lambda checked: self.guest_allowed_edit.setEnabled(not checked))
        form.addRow("全部工具", self.guest_allow_all_check)
        self.guest_allowed_edit = QLineEdit()
        self.guest_allowed_edit.setPlaceholderText(
            "cn_help, cn_codec/base64_encrypt（逐组或细化到 op，逗号分隔）")
        form.addRow("允许工具", self.guest_allowed_edit)

        def _spin(lo: int, hi: int, suffix: str = " 秒") -> NoWheelSpinBox:
            spin = NoWheelSpinBox()
            spin.setRange(lo, hi)
            spin.setSuffix(suffix)
            return spin

        self.guest_min_ttl_spin = _spin(1, 365 * 86400)
        self.guest_default_ttl_spin = _spin(1, 365 * 86400)
        self.guest_max_ttl_spin = _spin(1, 365 * 86400)
        self.guest_default_calls_spin = _spin(1, 1000000, " 次")
        self.guest_max_calls_spin = _spin(1, 1000000, " 次")
        self.guest_max_active_spin = _spin(1, 10000, " 把")
        for label, widget in (
            ("最短有效期", self.guest_min_ttl_spin),
            ("默认有效期", self.guest_default_ttl_spin),
            ("最长有效期", self.guest_max_ttl_spin),
            ("默认调用次数", self.guest_default_calls_spin),
            ("最大调用次数", self.guest_max_calls_spin),
            ("同时有效上限", self.guest_max_active_spin),
        ):
            form.addRow(label, widget)
        layout.addLayout(form)

        policy_row = QHBoxLayout()
        policy_row.setSpacing(8)
        save_policy_btn = QPushButton("保存策略（立即生效）")
        save_policy_btn.setObjectName("ghbtn-primary")
        save_policy_btn.clicked.connect(self._save_guest_policy)
        policy_row.addWidget(save_policy_btn)
        reload_policy_btn = QPushButton("重新读取策略")
        reload_policy_btn.setObjectName("ghbtn")
        reload_policy_btn.clicked.connect(self._load_guest_policy)
        policy_row.addWidget(reload_policy_btn)
        policy_row.addStretch(1)
        layout.addLayout(policy_row)

        create_row = QHBoxLayout()
        create_row.setSpacing(8)
        self.guest_name_edit = QLineEdit()
        self.guest_name_edit.setPlaceholderText("名称（可选）")
        create_row.addWidget(self.guest_name_edit, 1)
        self.guest_scope_edit = QLineEdit()
        self.guest_scope_edit.setPlaceholderText("允许工具（留空 = 继承策略；* = 全部）")
        create_row.addWidget(self.guest_scope_edit, 2)
        self.guest_ttl_spin = _spin(1, 365 * 86400)
        create_row.addWidget(self.guest_ttl_spin)
        self.guest_calls_spin = _spin(1, 1000000, " 次")
        create_row.addWidget(self.guest_calls_spin)
        self.guest_delay_spin = _spin(0, 365 * 86400)
        self.guest_delay_spin.setToolTip("延迟生效秒数（0 = 立即生效）")
        create_row.addWidget(self.guest_delay_spin)
        create_btn = QPushButton("签发临时密钥")
        create_btn.setObjectName("ghbtn-primary")
        create_btn.clicked.connect(self._create_guest_key)
        create_row.addWidget(create_btn)
        layout.addLayout(create_row)

        self.guest_table = QTableWidget(0, 8)
        self.guest_table.setHorizontalHeaderLabels(
            ("名称", "ID", "密钥", "允许工具", "生效", "过期", "调用", "状态"))
        self.guest_table.verticalHeader().setVisible(False)
        self.guest_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.guest_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        gheader = self.guest_table.horizontalHeader()
        gheader.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.guest_table.setColumnWidth(0, 120)
        self.guest_table.setColumnWidth(1, 110)
        self.guest_table.setColumnWidth(2, 120)
        self.guest_table.setColumnWidth(3, 170)
        self.guest_table.setColumnWidth(4, 130)
        self.guest_table.setColumnWidth(5, 130)
        self.guest_table.setColumnWidth(6, 70)
        self.guest_table.verticalHeader().setDefaultSectionSize(28)
        layout.addWidget(self.guest_table, 1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        refresh_btn = QPushButton("刷新列表")
        refresh_btn.setObjectName("ghbtn")
        refresh_btn.clicked.connect(self._refresh_guest_keys)
        actions_row.addWidget(refresh_btn)
        self.guest_actions_edit = QLineEdit()
        self.guest_actions_edit.setPlaceholderText(
            "选中一行后点右侧按钮操作；临时密钥的增删改立即生效（无需重启 MCP）")
        self.guest_actions_edit.setReadOnly(True)
        actions_row.addWidget(self.guest_actions_edit, 1)
        toggle_btn = QPushButton("撤销 / 恢复选中")
        toggle_btn.setObjectName("ghbtn")
        toggle_btn.clicked.connect(self._toggle_selected_guest_key)
        actions_row.addWidget(toggle_btn)
        reset_btn = QPushButton("重置次数")
        reset_btn.setObjectName("ghbtn")
        reset_btn.clicked.connect(self._reset_selected_guest_key)
        actions_row.addWidget(reset_btn)
        delete_btn = QPushButton("删除选中")
        delete_btn.setObjectName("ghbtn")
        delete_btn.clicked.connect(self._delete_selected_guest_key)
        actions_row.addWidget(delete_btn)
        layout.addLayout(actions_row)
        return host

    # -- 标签页 3：配置文件 -------------------------------------------------
    def _build_config_tab(self) -> QWidget:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(10)

        self.config_path_label = QLabel("")
        self.config_path_label.setObjectName("caption")
        self.config_path_label.setWordWrap(True)
        self.config_path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.config_path_label)

        self.config_edit = QPlainTextEdit()
        self.config_edit.setObjectName("io")
        self.config_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.config_edit, stretch=1)

        self.config_status = QLabel("")
        self.config_status.setObjectName("status-info")
        self.config_status.setWordWrap(True)
        layout.addWidget(self.config_status)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        reload_btn = QPushButton("重新读取")
        reload_btn.setObjectName("ghbtn")
        reload_btn.clicked.connect(self._load_config)
        save_btn = QPushButton("保存")
        save_btn.setObjectName("ghbtn-primary")
        save_btn.clicked.connect(self._save_config_file)
        default_btn = QPushButton("填入当前环境配置")
        default_btn.setObjectName("ghbtn")
        default_btn.setToolTip("生成当前运行环境（源码 / 打包）可用的 stdio 宿主配置")
        default_btn.clicked.connect(self._fill_default_config)
        buttons.addWidget(reload_btn)
        buttons.addWidget(default_btn)
        buttons.addWidget(save_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return host

    # ------------------------------------------------------------- 配置文件
    def _load_config(self) -> None:
        path = msc.config_path()
        self.config_path_label.setText(f"配置文件：{path}")
        self.config_edit.setPlainText(msc.read_config())

    def _save_config_file(self) -> None:
        text = self.config_edit.toPlainText()
        err = msc.validate_config(text)
        if err is not None:
            self._set_config_status(False, err)
            return
        try:
            msc.write_config(text)
        except OSError as exc:
            self._set_config_status(False, f"保存失败：{exc}")
            return
        self._set_config_status(True, "已保存到 mcp/mcp.json。")

    def _fill_default_config(self) -> None:
        self.config_edit.setPlainText(msc.default_host_config_text())
        self._set_config_status(
            True, "已填入当前环境的宿主配置（stdio），点击保存写入 mcp.json。")

    def _set_config_status(self, ok: bool, text: str) -> None:
        self.config_status.setText(text)
        self.config_status.setObjectName("status-ok" if ok else "status-err")
        self.config_status.style().unpolish(self.config_status)
        self.config_status.style().polish(self.config_status)

    # ------------------------------------------------------------- 状态
    def _host(self) -> str:
        return self.host_edit.text().strip() or msc.DEFAULT_HOST

    def _port(self) -> int:
        return int(self.port_spin.value())

    def _update_endpoint(self) -> None:
        self.endpoint_label.setText(f"http://{self._host()}:{self._port()}/mcp")

    def _save_config(self) -> None:
        self.store.load()
        self.store.setv(self._host(), "mcp_server", "host")
        self.store.setv(self._port(), "mcp_server", "port")
        self.store.save()

    def _refresh_status(self) -> None:
        ui_host, ui_port = self._host(), self._port()
        managed = self._manager.running
        host = self._manager.host if managed else ui_host
        port = self._manager.port if managed else ui_port
        probe = msc.probe_status(host, port)
        listening = bool(probe.get("listening"))
        service_ok = bool(probe.get("service_ok"))
        info = probe.get("health") or {}
        pid = probe.get("pid")

        if listening and service_ok and managed:
            text = (f"运行中　·　http://{host}:{port}/mcp　·　PID {pid}"
                    f"　·　v{info.get('version', '?')}"
                    f"　·　{info.get('tool_count', '?')} 工具"
                    f" / {info.get('op_count', '?')} op")
            obj = "status-ok"
        elif listening and service_ok and not managed:
            text = (f"监听中（由外部进程管理）　·　http://{host}:{port}/mcp"
                    f"　·　v{info.get('version', '?')}")
            obj = "status-warn"
        elif listening and not service_ok and managed:
            text = (f"服务进程在运行，但 /__health 检查失败"
                    f"（可能密钥不匹配、版本过旧或启动未完成）")
            obj = "status-warn"
        elif listening and not service_ok:
            text = f"端口 {port} 已被其他程序占用（不是 CFergo MCP 服务）"
            obj = "status-err"
        elif managed and not listening:
            text = f"进程存活但尚未监听　·　PID {pid}　·　正在启动或启动失败（查看日志）"
            obj = "status-info"
        else:
            text = "已停止"
            obj = "status-info"

        if managed and (host != ui_host or port != ui_port):
            text += "　·　配置已修改，重启后生效"

        self.status_label.setText(text)
        self.status_label.setObjectName(obj)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

        self.start_btn.setEnabled(not listening and not managed)
        self.stop_btn.setEnabled(managed)
        self.restart_btn.setEnabled(managed)

        self._refresh_sessions(listening, service_ok)
        self._refresh_traces(listening, service_ok)

    def _refresh_sessions(self, listening: bool, service_ok: bool = True) -> None:
        """刷新「活跃连接」面板（仅 HTTP 模式；stdio / 未监听时显示提示）。"""
        if self._manager.running:
            host, port = self._manager.host, self._manager.port
        else:
            host, port = self._host(), self._port()
        if not listening:
            self.sessions_summary.setText("服务未启动，暂无连接信息。")
            self.sessions_table.setRowCount(0)
            return
        if not service_ok:
            self.sessions_summary.setText(
                "端口上的服务不是 CFergo MCP 或健康检查失败，无法读取连接信息。")
            self.sessions_table.setRowCount(0)
            return

        data = msc.fetch_sessions(host, port)
        if data is None:
            self.sessions_summary.setText(
                "无法获取连接信息（服务可能为旧版本，不支持 /__sessions 端点）。")
            self.sessions_table.setRowCount(0)
            return

        sessions = data.get("sessions", [])
        count = data.get("count", len(sessions))
        transport = data.get("transport", "?")
        self.sessions_summary.setText(
            f"当前 {count} 个活跃连接（transport: {transport}）。")
        self.sessions_table.setRowCount(len(sessions))
        for row, s in enumerate(sessions):
            sid = str(s.get("session_id", ""))
            client = str(s.get("client", ""))
            ua = str(s.get("user_agent", ""))
            last = s.get("last_seen")
            try:
                import datetime
                t = datetime.datetime.fromtimestamp(float(last))
                seen = t.strftime("%H:%M:%S")
            except (TypeError, ValueError, OSError):
                seen = "—"
            for col, val in enumerate((sid, client, ua, seen)):
                item = QTableWidgetItem(val)
                if col == 0:
                    item.setToolTip(sid)
                elif col == 2:
                    item.setToolTip(ua)
                self.sessions_table.setItem(row, col, item)
            # 断开按钮（软断开：客户端下次请求收到 410 并失效）
            btn = QPushButton("断开")
            btn.setObjectName("ghost")
            btn.setToolTip("断开该连接（客户端下次请求时生效）")
            btn.setEnabled(not bool(s.get("disconnecting")))
            btn.clicked.connect(lambda _c=False, s_id=sid: self._disconnect(s_id))
            self.sessions_table.setCellWidget(row, 4, btn)

    def _refresh_traces(self, listening: bool, service_ok: bool = True) -> None:
        """刷新「调用轨迹」面板（HTTP 模式；stdio 无 HTTP 端点）。"""
        if not listening:
            self.traces_summary.setText("服务未启动，暂无调用轨迹。")
            self.traces_table.setRowCount(0)
            return
        if not service_ok:
            self.traces_summary.setText(
                "端口上的服务不是 CFergo MCP 或健康检查失败，无法读取调用轨迹。")
            self.traces_table.setRowCount(0)
            return
        if self._manager.running:
            host, port = self._manager.host, self._manager.port
        else:
            host, port = self._host(), self._port()
        data = msc.fetch_traces(host, port, limit=50)
        if data is None:
            self.traces_summary.setText(
                "无法获取调用轨迹（服务可能为旧版本，不支持 /__traces 端点）。")
            self.traces_table.setRowCount(0)
            return
        traces = data.get("traces", [])
        total = data.get("total", len(traces))
        self.traces_summary.setText(
            f"最近 {len(traces)} 条 / 共 {total} 条调用记录"
            f"（transport: {data.get('transport', '?')}）。")
        self.traces_table.setRowCount(len(traces))
        for row, t in enumerate(traces):
            ok = bool(t.get("ok"))
            params = t.get("params")
            try:
                import json
                params_text = json.dumps(params, ensure_ascii=False) if params else ""
            except (TypeError, ValueError):
                params_text = str(params)
            if len(params_text) > 160:
                params_text = params_text[:160] + "…"
            caller = t.get("caller") or {}
            caller_text = str(t.get("caller_id") or caller.get("session_id") or "")
            client_name = str(caller.get("client_name") or "")
            if client_name:
                caller_text = f"{caller_text} ({client_name})"
            values = (
                str(t.get("time") or ""),
                caller_text,
                str(t.get("tool") or ""),
                str(t.get("op") or ""),
                "成功" if ok else f"失败（{t.get('error_code') or '?'}）",
                f"{float(t.get('elapsed_ms') or 0):.1f}",
                params_text,
            )
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setToolTip(val)
                self.traces_table.setItem(row, col, item)

    def _disconnect(self, session_id: str) -> None:
        """踢除单个连接。"""
        if not session_id:
            return
        if self._manager.running:
            host, port = self._manager.host, self._manager.port
        else:
            host, port = self._host(), self._port()
        ok = msc.disconnect_session(host, port, session_id)
        if ok:
            self._append_log(f">>> 已请求断开连接 {session_id[:12]}…")
        else:
            self._append_log(f"[warn] 断开失败（连接可能已失效或服务版本不支持）")
        self._refresh_status()

    # --------------------------------------------------------- 游客 / 临时密钥
    def _guest_module(self):
        import importlib
        mcp_dir = msc.project_root() / "mcp"
        if str(mcp_dir) not in sys.path:
            sys.path.insert(0, str(mcp_dir))
        return importlib.import_module("cfergo_mcp.guest")

    def _load_guest_policy(self) -> None:
        if not hasattr(self, "guest_enabled_check"):
            return
        try:
            guest = self._guest_module()
            policy = guest.read_policy()
        except Exception as exc:  # noqa: BLE001
            self.guest_summary.setText(f"无法读取游客策略：{exc}")
            return
        self.guest_enabled_check.setChecked(bool(policy["enabled"]))
        allow_all = guest.ALL_TOOLS in policy["allowed_tools"]
        self.guest_allow_all_check.setChecked(allow_all)
        self.guest_allowed_edit.setText(", ".join(
            spec for spec in policy["allowed_tools"]
            if spec != guest.ALL_TOOLS))
        self.guest_allowed_edit.setEnabled(not allow_all)
        self.guest_min_ttl_spin.setValue(int(policy["min_ttl_seconds"]))
        self.guest_default_ttl_spin.setValue(int(policy["default_ttl_seconds"]))
        self.guest_max_ttl_spin.setValue(int(policy["max_ttl_seconds"]))
        self.guest_default_calls_spin.setValue(int(policy["default_max_calls"]))
        self.guest_max_calls_spin.setValue(int(policy["max_calls"]))
        self.guest_max_active_spin.setValue(int(policy["max_active_keys"]))
        try:
            active = guest.active_key_count()
        except Exception:  # noqa: BLE001
            active = 0
        self.guest_summary.setText(
            f"当前策略：允许范围 {', '.join(policy['allowed_tools'])}；有效期 "
            f"{policy['min_ttl_seconds']}–{policy['max_ttl_seconds']} 秒"
            f"（默认 {policy['default_ttl_seconds']} 秒）；调用次数 1–{policy['max_calls']} 次"
            f"（默认 {policy['default_max_calls']} 次）；同时有效上限 "
            f"{policy['max_active_keys']} 把（当前有效 {active} 把）。"
            " 临时密钥只能落在管理员约束范围内，修改策略立即约束已有密钥。")
        if hasattr(self, "guest_ttl_spin"):
            self.guest_ttl_spin.setValue(int(policy["default_ttl_seconds"]))
            self.guest_calls_spin.setValue(int(policy["default_max_calls"]))
        self._refresh_guest_keys()

    def _save_guest_policy(self) -> None:
        try:
            guest = self._guest_module()
            specs = ([guest.ALL_TOOLS] if self.guest_allow_all_check.isChecked()
                     else guest.split_items(self.guest_allowed_edit.text()))
            patch = {
                "enabled": self.guest_enabled_check.isChecked(),
                "allowed_tools": specs,
                "min_ttl_seconds": int(self.guest_min_ttl_spin.value()),
                "default_ttl_seconds": int(self.guest_default_ttl_spin.value()),
                "max_ttl_seconds": int(self.guest_max_ttl_spin.value()),
                "default_max_calls": int(self.guest_default_calls_spin.value()),
                "max_calls": int(self.guest_max_calls_spin.value()),
                "max_active_keys": int(self.guest_max_active_spin.value()),
            }
            guest.save_policy(patch)
            self.store.load()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", f"游客策略保存失败：{exc}")
            return
        self._load_guest_policy()
        self._append_log(">>> 游客策略已保存（立即生效，无需重启 MCP）")
        QMessageBox.information(
            self, "游客策略",
            "策略已保存并立即生效（无需重启 MCP 服务）。")

    def _refresh_guest_keys(self) -> None:
        if not hasattr(self, "guest_table"):
            return
        try:
            guest = self._guest_module()
            keys = guest.list_guest_keys(include_tokens=True)
        except Exception as exc:  # noqa: BLE001
            self.guest_actions_edit.setText(f"无法读取临时密钥：{exc}")
            return
        labels = {
            "active": "有效", "key_revoked": "已撤销",
            "key_not_yet_valid": "未生效", "key_expired": "已过期",
            "quota_exceeded": "次数耗尽",
        }

        def _fmt(ts) -> str:
            try:
                return time.strftime("%m-%d %H:%M:%S", time.localtime(float(ts)))
            except (TypeError, ValueError, OSError):
                return "—"

        self.guest_table.setRowCount(len(keys))
        for row, item in enumerate(keys):
            token = str(item.get("token") or "")
            masked = (token[:6] + "…" + token[-4:]) if len(token) > 12 else "…"
            values = (
                str(item.get("name") or ""),
                str(item.get("id") or ""),
                masked,
                ", ".join(item.get("allowed_tools") or []),
                _fmt(item.get("not_before")),
                _fmt(item.get("expires_at")),
                f"{int(item.get('used_calls') or 0)} / {int(item.get('max_calls') or 0)}",
                labels.get(str(item.get("status") or ""), str(item.get("status") or "")),
            )
            for col, val in enumerate(values):
                cell = QTableWidgetItem(val)
                cell.setToolTip(val)
                if col == 1:
                    cell.setData(Qt.ItemDataRole.UserRole, item.get("id"))
                if col == 1:
                    cell.setData(Qt.ItemDataRole.UserRole + 1, bool(item.get("revoked")))
                self.guest_table.setItem(row, col, cell)
        self.guest_actions_edit.setText(f"共 {len(keys)} 把临时密钥。")

    def _selected_guest_row(self) -> dict | None:
        rows = self.guest_table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        id_item = self.guest_table.item(row, 1)
        name_item = self.guest_table.item(row, 0)
        if id_item is None:
            return None
        return {
            "id": str(id_item.data(Qt.ItemDataRole.UserRole) or id_item.text()),
            "name": name_item.text() if name_item is not None else "",
            "revoked": bool(id_item.data(Qt.ItemDataRole.UserRole + 1)),
        }

    def _create_guest_key(self) -> None:
        try:
            guest = self._guest_module()
            body = {
                "name": self.guest_name_edit.text().strip(),
                "allowed_tools": self.guest_scope_edit.text().strip() or None,
                "ttl_seconds": int(self.guest_ttl_spin.value()),
                "max_calls": int(self.guest_calls_spin.value()),
                "starts_in_seconds": int(self.guest_delay_spin.value()),
            }
            result = guest.create_guest_key_request(body, created_via="admin")
            self.store.load()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "签发失败", str(exc))
            return
        self._refresh_guest_keys()
        key = result["key"]
        QMessageBox.information(
            self, "已签发临时密钥",
            f"临时密钥（仅显示这一次，请妥善保存）：\n\n{result['token']}\n\n"
            f"ID：{key.get('id')}\n允许工具：{', '.join(key.get('allowed_tools') or [])}\n"
            f"最大调用次数：{key.get('max_calls')}\n"
            f"过期时间：{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(key.get('expires_at') or 0))}\n\n"
            "密钥的增删改立即生效（无需重启 MCP）。")
        self._append_log(
            f">>> 已签发临时密钥 {key.get('id')}（范围：{', '.join(key.get('allowed_tools') or [])}）")

    def _toggle_selected_guest_key(self) -> None:
        selected = self._selected_guest_row()
        if not selected:
            QMessageBox.information(self, "临时密钥", "请先在列表中选中一行。")
            return
        try:
            guest = self._guest_module()
            guest.set_guest_key_revoked(selected["id"], not selected["revoked"])
            self.store.load()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "操作失败", str(exc))
            return
        self._refresh_guest_keys()
        self._append_log(
            f">>> 已{'恢复' if selected['revoked'] else '撤销'}临时密钥 {selected['id']}")

    def _reset_selected_guest_key(self) -> None:
        selected = self._selected_guest_row()
        if not selected:
            QMessageBox.information(self, "临时密钥", "请先在列表中选中一行。")
            return
        try:
            guest = self._guest_module()
            guest.reset_guest_key_usage(selected["id"])
            self.store.load()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "操作失败", str(exc))
            return
        self._refresh_guest_keys()
        self._append_log(f">>> 已重置临时密钥 {selected['id']} 的调用次数")

    def _delete_selected_guest_key(self) -> None:
        selected = self._selected_guest_row()
        if not selected:
            QMessageBox.information(self, "临时密钥", "请先在列表中选中一行。")
            return
        reply = QMessageBox.question(
            self, "删除临时密钥",
            f"确定删除临时密钥 {selected['id']}（{selected['name']}）？\n"
            "使用它的客户端将立即无法访问 MCP。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            guest = self._guest_module()
            guest.delete_guest_key(selected["id"])
            self.store.load()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self._refresh_guest_keys()
        self._append_log(f">>> 已删除临时密钥 {selected['id']}")

    # ------------------------------------------------------------- 鉴权密钥池
    def _auth_module(self):
        import importlib
        mcp_dir = msc.project_root() / "mcp"
        if str(mcp_dir) not in sys.path:
            sys.path.insert(0, str(mcp_dir))
        return importlib.import_module("cfergo_mcp.auth")

    def _current_tokens(self) -> list[str]:
        cfg = self.store.get("mcp_server", default={}) or {}
        auth = self._auth_module()
        pool = auth.normalize_pool(cfg.get("auth_tokens"))
        if pool:
            return pool
        # 兼容旧单值字段
        legacy = str(cfg.get("auth_token") or "").strip()
        return [legacy] if legacy else []

    def _save_tokens(self, tokens: list[str]) -> None:
        auth = self._auth_module()
        clean = auth.normalize_pool(tokens)
        self.store.load()
        self.store.setv(clean, "mcp_server", "auth_tokens")
        # 清掉旧字段，避免与新池语义冲突（新池优先，旧值不再生效）
        self.store.setv("", "mcp_server", "auth_token")
        self.store.save()
        self._refresh_auth_status()
        self._apply_config_change("鉴权密钥池已更新")

    @staticmethod
    def _mask_token(token: str) -> str:
        return token[:6] + "…" + token[-4:] if len(token) > 12 else "…"

    def _refresh_auth_status(self) -> None:
        if not hasattr(self, "auth_status"):
            return
        tokens = self._current_tokens()
        if tokens:
            self.auth_status.setText(
                f"已启用鉴权：密钥池 {len(tokens)} 把，命中任意一把即可通过"
                "（HTTP 服务重启后生效）。")
        else:
            self.auth_status.setText(
                "未启用鉴权——任何能访问该端口的人都可调用全部工具。"
                "建议新增密钥，尤其当监听地址非 127.0.0.1 时。")
        self.auth_list.clear()
        for token in tokens:
            item = QListWidgetItem(self._mask_token(token))
            item.setData(Qt.ItemDataRole.UserRole, token)  # 存完整值供删除比对
            item.setToolTip("完整密钥不展示；删除按键值精确匹配")
            self.auth_list.addItem(item)

    def _generate_token(self) -> None:
        auth = self._auth_module()
        token = auth.generate_token()
        tokens = self._current_tokens()
        if token in tokens:  # 理论上不可能，防御性
            return
        tokens.append(token)
        self._save_tokens(tokens)
        QMessageBox.information(
            self, "已新增鉴权密钥",
            f"新密钥（仅显示这一次，请妥善保存）：\n\n{token}\n\n"
            f"当前密钥池共 {len(tokens)} 把，任意一把均可通过。\n"
            "调用方需在请求头带上：\nAuthorization: Bearer <密钥>\n\n"
            "HTTP 服务重启后生效。")
        self._append_log(f">>> 已新增鉴权密钥（当前池 {len(tokens)} 把，重启后生效）")

    def _delete_selected_tokens(self) -> None:
        selected = self.auth_list.selectedItems()
        if not selected:
            QMessageBox.information(self, "删除密钥", "请先在列表中选中要删除的密钥。")
            return
        to_delete = {str(it.data(Qt.ItemDataRole.UserRole)) for it in selected}
        tokens = self._current_tokens()
        remaining = [t for t in tokens if t not in to_delete]
        if len(remaining) == len(tokens):
            return
        self._save_tokens(remaining)
        if remaining:
            self._append_log(
                f">>> 已删除 {len(to_delete)} 把密钥（剩余 {len(remaining)} 把）")
        else:
            self._append_log("[warn] 已删除全部密钥，密钥池现为空（重启后无鉴权）")

    def _clear_token(self) -> None:
        tokens = self._current_tokens()
        if not tokens:
            return
        reply = QMessageBox.question(
            self, "清空鉴权密钥池",
            f"将删除全部 {len(tokens)} 把密钥，此后 HTTP 服务不再鉴权，"
            "任何能访问该端口的人都能调用全部工具。确定继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._save_tokens([])
        self._append_log("[warn] 已清空鉴权密钥池（重启 HTTP 服务后生效）")

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _emit_log(self, line: str) -> None:
        """线程安全日志入口：后台线程调用此方法，实际写控件经信号回主线程。"""
        self._log_signal.emit(line)

    # ------------------------------------------------------------- 控制
    def _start(self) -> None:
        self._save_config()
        self._update_endpoint()
        host, port = self._host(), self._port()
        err = msc.preflight(host, port)
        if err:
            self._append_log(f"[错误] {err}")
            self._refresh_status()
            return
        self._append_log(f">>> 启动 MCP HTTP 服务（{host}:{port}）")
        ok = self._manager.start(host, port, on_output=self._emit_log)
        if not ok:
            if self._manager.last_error:
                self._append_log(f"[错误] {self._manager.last_error}")
            self._refresh_status()
            return
        self._refresh_status()

    def _stop(self) -> None:
        self._append_log(">>> 停止 MCP HTTP 服务")
        self._manager.stop()
        self._refresh_status()

    def _restart(self) -> None:
        self._append_log(">>> 重启 MCP HTTP 服务")
        self._stop()
        self._start()

    def _apply_config_change(self, message: str) -> None:
        """配置保存后：本界面拉起的服务自动重启；外部服务仅提示手动重启。"""
        if self._manager.running:
            self._append_log(f">>> {message}，自动重启服务使配置生效…")
            self._restart()
        elif msc.port_open(self._host(), self._port()):
            self._append_log(f"[warn] {message}；当前服务由外部进程管理，请手动重启后生效")
        else:
            self._append_log(f"{message}（服务启动后生效）")

    # ------------------------------------------------------------- 生命周期
    def shutdown(self) -> None:
        """退出时停止由本界面拉起的服务进程。"""
        self._poll.stop()
        self._manager.stop()
