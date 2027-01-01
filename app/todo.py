# -*- coding: utf-8 -*-
"""待办事项数据模型与持久化。

纯逻辑、无 UI：负责待办的增删改查、分组维护、完成状态切换，并写回
``store`` 的 ``todo`` 配置节（``todo.todos`` / ``todo.groups``）。

数据结构
--------
每个待办是一个 dict：:

    {
        "id": str,          # 唯一 id（uuid4 十六进制）
        "title": str,       # 标题（必填，列表显示用）
        "content": str,     # 内容（Markdown，可空）
        "group": str,       # 分组名（空字符串 = 未分组）
        "time": str,        # 截止时间（自由文本，不做定时任务）
        "done": bool,       # 是否完成
    }

约定
----
- ``id`` 用 ``uuid.uuid4().hex``，删除 / 更新按 id 定位，避免依赖列表下标；
- 未完成的待办才会被悬浮球计数（``active_count``）；
- 分组在新增 / 修改时自动登记进 ``todo.groups``（去重、保序）。
"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from PySide6.QtCore import QObject, Signal

#: 未分组待办的占位分组名（界面显示为「未分组」）
GROUP_NONE = ""

#: 分组展示顺序：未分组恒在最前，其余按首次创建顺序
_GROUP_NONE_LABEL = "未分组"


def _load_todos(store) -> list[dict]:
    """读取待办列表（缺失 / 损坏时返回空列表）。"""
    data = store.get("todo", "todos", default=None)
    if not isinstance(data, list):
        return []
    return [t for t in data if isinstance(t, dict)]


def _load_groups(store) -> list[str]:
    data = store.get("todo", "groups", default=None)
    if not isinstance(data, list):
        return []
    return [str(g) for g in data]


def _save(store, todos: list[dict], groups: list[str]) -> None:
    store.setv(todos, "todo", "todos")
    store.setv(groups, "todo", "groups")
    store.save()
    _emit_changed()


# ---------------------------------------------------------------------------
# 变更信号中枢（悬浮球订阅，待办增删改后自动刷新计数）
# ---------------------------------------------------------------------------
class TodoHub(QObject):
    """待办变更广播：任何增删改后发出 changed 信号。"""

    changed = Signal()


_HUB: TodoHub | None = None
_HUB_LOCK = threading.Lock()


def hub() -> TodoHub:
    """取全局待办变更中枢单例。"""
    global _HUB
    if _HUB is None:
        with _HUB_LOCK:
            if _HUB is None:
                _HUB = TodoHub()
    return _HUB


def _emit_changed() -> None:
    hub().changed.emit()


def all_todos(store) -> list[dict]:
    """全部待办（保序）。"""
    return _load_todos(store)


def active_todos(store) -> list[dict]:
    """未完成的待办（保序）。"""
    return [t for t in _load_todos(store) if not t.get("done")]


def active_count(store) -> int:
    """未完成待办数量（悬浮球计数用）。"""
    return len(active_todos(store))


def groups(store) -> list[str]:
    """全部分组名（保序，不含未分组占位）。"""
    return _load_groups(store)


def add_todo(store, title: str, content: str = "", group: str = "",
             time: str = "") -> dict:
    """新增一个待办，返回新待办 dict。"""
    todo: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "title": title,
        "content": content,
        "group": group,
        "time": time,
        "done": False,
    }
    todos = _load_todos(store)
    todos.append(todo)
    gs = _load_groups(store)
    if group and group not in gs:
        gs.append(group)
    _save(store, todos, gs)
    return todo


def update_todo(store, todo_id: str, **fields) -> dict | None:
    """按 id 更新待办字段，返回更新后的待办（找不到返回 None）。

    ``fields`` 为要改的键值（title/content/group/time/done）。
    若修改了 group 且非空，自动登记进分组列表。
    """
    todos = _load_todos(store)
    gs = _load_groups(store)
    target = None
    for t in todos:
        if t.get("id") == todo_id:
            target = t
            break
    if target is None:
        return None
    for key, value in fields.items():
        target[key] = value
    new_group = target.get("group", "")
    if new_group and new_group not in gs:
        gs.append(new_group)
    _save(store, todos, gs)
    return target


def delete_todo(store, todo_id: str) -> bool:
    """按 id 删除待办，返回是否删除成功。"""
    todos = _load_todos(store)
    before = len(todos)
    todos = [t for t in todos if t.get("id") != todo_id]
    if len(todos) == before:
        return False
    _save(store, todos, _load_groups(store))
    return True


def toggle_done(store, todo_id: str) -> dict | None:
    """切换完成状态，返回更新后的待办。"""
    todos = _load_todos(store)
    target = next((t for t in todos if t.get("id") == todo_id), None)
    if target is None:
        return None
    target["done"] = not bool(target.get("done"))
    _save(store, todos, _load_groups(store))
    return target


def set_done(store, todo_id: str, done: bool) -> dict | None:
    """显式设置完成状态，返回更新后的待办。"""
    return update_todo(store, todo_id, done=bool(done))


def add_group(store, name: str) -> bool:
    """登记一个新分组（去重）。"""
    gs = _load_groups(store)
    if not name or name in gs:
        return False
    gs.append(name)
    _save(store, _load_todos(store), gs)
    return True


def rename_group(store, old: str, new: str) -> None:
    """重命名分组：同时更新所有引用该分组的待办。"""
    todos = _load_todos(store)
    gs = _load_groups(store)
    if old in gs:
        gs[gs.index(old)] = new
    for t in todos:
        if t.get("group") == old:
            t["group"] = new
    _save(store, todos, gs)


def delete_group(store, name: str) -> None:
    """删除分组：引用该分组的待办归入「未分组」。"""
    todos = _load_todos(store)
    gs = _load_groups(store)
    if name in gs:
        gs.remove(name)
    for t in todos:
        if t.get("group") == name:
            t["group"] = GROUP_NONE
    _save(store, todos, gs)
