# -*- coding: utf-8 -*-
"""游客 / 临时密钥：策略约束、签发、校验与调用配额。

设计要点
--------
- **管理员固定密钥**仍保存在 ``mcp_server.auth_tokens``（全量权限、长期有效）；
- **临时密钥**保存在 ``mcp_server.guest_keys``，每条记录包含：

  ``id / name / token / created_at / not_before / expires_at /
  allowed_tools / max_calls / used_calls / revoked / last_used_at``

- **管理员策略**保存在 ``mcp_server.guest_policy``，约束游客/临时密钥能触及的
  最大范围：是否允许游客自助生成、允许的工具/操作范围、TTL 区间、最大调用
  次数、同时有效的密钥数上限；
- 临时密钥的**工具范围**只允许是管理员策略范围的子集（``*`` 表示“管理员允许的
  全部”，不是无条件的全部工具）；判断时同时校验「密钥自身范围」与「当前管理员
  策略范围」，管理员缩小策略后已有密钥立即受到新约束；
- 游客自助生成（``created_via="guest"``）受策略约束；管理员创建
  （``created_via="admin"``）可指定更完整参数，但仍会被裁剪进策略范围；
- 调用次数由 MCP 服务在每次工具调用前**原子扣减**（跨进程文件锁保护
  config.json 的读-改-写），避免 Web 后台 / 桌面端并发修改时丢更新；
- 所有时间戳为 Unix 秒（float）。``not_before`` 为生效时间，``expires_at`` 为
  过期时间，``now < not_before`` → 未生效，``now >= expires_at`` → 已过期。
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Iterable

from .auth import generate_token, normalize_pool

#: 配置节 / 键名（与 app.store.DEFAULTS 对应）
SECTION = "mcp_server"
ADMIN_TOKENS_KEY = "auth_tokens"
LEGACY_ADMIN_KEY = "auth_token"
POLICY_KEY = "guest_policy"
KEYS_KEY = "guest_keys"

#: 通配符：表示“管理员策略允许的全部工具”
ALL_TOOLS = "*"

#: 策略默认值（与 app.store.DEFAULTS["mcp_server"]["guest_policy"] 保持一致）
DEFAULT_POLICY: dict[str, Any] = {
    "enabled": True,
    # 默认范围保守：只允许 cn_help（发现 / 契约查询），管理员可在后台放开
    "allowed_tools": ["cn_help"],
    "min_ttl_seconds": 60,
    "default_ttl_seconds": 3600,
    "max_ttl_seconds": 86400,
    "default_max_calls": 100,
    "max_calls": 1000,
    "max_active_keys": 50,
}

#: 工具范围条目的语法：``*`` | ``cn_xxx`` | ``cn_xxx/op_name``
_TOOL_SPEC_RE = re.compile(r"^(?:\*|cn_[a-z0-9_]+(?:/[A-Za-z0-9_]+)?)$")

#: 临时密钥会写回的最低上限，避免管理员配置异常值
_HARD_MAX_KEYS = 10000


class GuestKeyError(Exception):
    """游客密钥相关的可控错误（带 HTTP 状态码与统一错误码）。"""

    def __init__(self, code: str, message: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status

    def to_dict(self) -> dict[str, Any]:
        return {"ok": False, "error": self.code, "message": self.message}


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------
def _config_path() -> Path | None:
    try:
        from app.store import config_file
        return config_file()
    except Exception:  # noqa: BLE001 - 独立运行（无 app 包）时降级
        try:
            from .bootstrap import settings
            store = getattr(settings(), "_store", None)
            path = getattr(store, "path", None)
            return Path(path) if path else None
        except Exception:  # noqa: BLE001
            return None


def read_mcp_section() -> dict[str, Any]:
    """读取最新配置的 ``mcp_server`` 节（每次直接读盘，保证多进程一致）。"""
    path = _config_path()
    if path is None:
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    section = raw.get(SECTION)
    return section if isinstance(section, dict) else {}


def update_mcp_section(mutator):
    """在跨进程文件锁内读-改-写 ``mcp_server`` 节。

    ``mutator(section)`` 原地修改并返回结果；抛异常时不落盘。
    """
    try:
        from app.store import update_config
    except Exception as exc:  # noqa: BLE001
        raise GuestKeyError("internal", f"配置存储不可用：{exc}", 500) from exc

    def _wrap(raw: dict) -> Any:
        section = raw.get(SECTION)
        if not isinstance(section, dict):
            section = {}
            raw[SECTION] = section
        return mutator(section)

    return update_config(_wrap, _config_path())


def _admin_tokens_from_section(section: dict[str, Any]) -> list[str]:
    pool = normalize_pool(section.get(ADMIN_TOKENS_KEY))
    if not pool:
        legacy = str(section.get(LEGACY_ADMIN_KEY) or "").strip()
        if legacy:
            pool = [legacy]
    return pool


def read_admin_tokens() -> list[str]:
    """管理员固定密钥池（含旧单值字段兼容）。"""
    return _admin_tokens_from_section(read_mcp_section())


def read_guest_keys() -> list[dict[str, Any]]:
    raw = read_mcp_section().get(KEYS_KEY)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


def read_policy() -> dict[str, Any]:
    return normalize_policy(read_mcp_section().get(POLICY_KEY))


# ---------------------------------------------------------------------------
# 策略规范化
# ---------------------------------------------------------------------------
def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "y", "on", "是", "真"):
            return True
        if text in ("0", "false", "no", "n", "off", "否", "假", ""):
            return False
    return default


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        if isinstance(value, float):
            if not value.is_integer():
                return default
            return int(value)
        return int(str(value).strip())
    except (TypeError, ValueError, OverflowError):
        return default


def split_items(value: Any) -> list[str]:
    """把字符串（逗号 / 分号 / 换行 / 空格分隔）或列表规整为去重有序列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        parts: list[str] = []
        for chunk in value.replace("\r", "\n").replace("，", ",").replace("、", ",").split("\n"):
            for piece in chunk.replace(";", ",").replace("；", ",").split(","):
                parts.extend(piece.split())
        raw_items: Iterable[Any] = parts
    elif isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raw_items = [value]
    seen: set[str] = set()
    out: list[str] = []
    for item in raw_items:
        text = str(item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def normalize_tool_specs(value: Any) -> list[str]:
    """规范化工具范围：结构非法条目会被丢弃；出现 ``*`` 则合并为 ``["*"]``。"""
    specs = [item for item in split_items(value) if _TOOL_SPEC_RE.match(item)]
    if ALL_TOOLS in specs:
        return [ALL_TOOLS]
    return specs


def _tool_registry() -> dict[str, list[str]]:
    """返回 ``{工具组名: [op 名, ...]}``；导入失败时返回空 dict（降级为仅语法校验）。"""
    try:
        from .ops import GROUPS
    except Exception:  # noqa: BLE001
        return {}
    return {group.name: group.op_names() for group in GROUPS}


def validate_tool_specs(specs: Iterable[str]) -> list[str]:
    """校验工具范围里的每个条目都对应真实工具 / op（``*`` 直接通过）。"""
    cleaned = normalize_tool_specs(list(specs))
    registry = _tool_registry()
    if not registry or ALL_TOOLS in cleaned:
        return cleaned
    for spec in cleaned:
        if "/" in spec:
            tool, op = spec.split("/", 1)
            if tool not in registry or op not in registry[tool]:
                raise GuestKeyError(
                    "invalid_tool", f"工具范围条目不存在：{spec}", 400)
        elif spec not in registry:
            raise GuestKeyError(
                "invalid_tool",
                f"未知工具组：{spec}（可用：{', '.join(registry)} 或 * 表示管理员允许的全部）",
                400)
    return cleaned


def normalize_policy(raw: Any) -> dict[str, Any]:
    """把任意输入规范化为合法策略（缺失 / 非法字段回退默认值并裁剪区间）。"""
    data = raw if isinstance(raw, dict) else {}
    default = DEFAULT_POLICY
    min_ttl = max(1, _as_int(data.get("min_ttl_seconds"), default["min_ttl_seconds"]))
    max_ttl = max(min_ttl, _as_int(data.get("max_ttl_seconds"), default["max_ttl_seconds"]))
    default_ttl = _as_int(data.get("default_ttl_seconds"), default["default_ttl_seconds"])
    default_ttl = max(min_ttl, min(max_ttl, default_ttl))

    max_calls = max(1, _as_int(data.get("max_calls"), default["max_calls"]))
    default_calls = _as_int(data.get("default_max_calls"), default["default_max_calls"])
    default_calls = max(1, min(max_calls, default_calls))
    max_active = _as_int(data.get("max_active_keys"), default["max_active_keys"])
    max_active = max(1, min(_HARD_MAX_KEYS, max_active))

    if "allowed_tools" in data:
        specs = normalize_tool_specs(data.get("allowed_tools"))
        if not specs:
            specs = [ALL_TOOLS] if data.get("allowed_tools") == ALL_TOOLS else list(default["allowed_tools"])
    else:
        specs = list(default["allowed_tools"])
    return {
        "enabled": _as_bool(data.get("enabled"), bool(default["enabled"])),
        "allowed_tools": specs,
        "min_ttl_seconds": min_ttl,
        "default_ttl_seconds": default_ttl,
        "max_ttl_seconds": max_ttl,
        "default_max_calls": default_calls,
        "max_calls": max_calls,
        "max_active_keys": max_active,
    }


def save_policy(patch: dict[str, Any]) -> dict[str, Any]:
    """合并补丁并保存管理员策略（工具范围会校验真实存在）。"""
    if not isinstance(patch, dict):
        raise GuestKeyError("invalid_param", "策略必须是对象", 400)

    def mutate(section: dict[str, Any]) -> dict[str, Any]:
        current = normalize_policy(section.get(POLICY_KEY))
        merged = dict(current)
        for key in ("enabled", "allowed_tools", "min_ttl_seconds",
                    "default_ttl_seconds", "max_ttl_seconds",
                    "default_max_calls", "max_calls", "max_active_keys"):
            if key in patch:
                merged[key] = patch[key]
        specs = validate_tool_specs(merged.get("allowed_tools"))
        if not specs:
            raise GuestKeyError("invalid_tool", "allowed_tools 不能为空", 400)
        merged["allowed_tools"] = specs
        policy = normalize_policy(merged)
        section[POLICY_KEY] = policy
        return policy

    return update_mcp_section(mutate)


# ---------------------------------------------------------------------------
# 范围匹配
# ---------------------------------------------------------------------------
def spec_allows(spec: str, tool: str, op: str) -> bool:
    if spec == ALL_TOOLS:
        return True
    if spec == tool:
        return True
    return spec == f"{tool}/{op}"


def scope_allows(specs: Iterable[str], tool: str, op: str) -> bool:
    """工具/op 是否落在范围列表内（逐条完整比较，不做提前返回泄露）。"""
    result = False
    for spec in specs or ():
        result |= spec_allows(str(spec), tool, op)
    return result


def _policy_covers(spec: str, policy_specs: list[str]) -> bool:
    """管理员策略是否覆盖某个请求范围条目。"""
    if spec == ALL_TOOLS or ALL_TOOLS in policy_specs:
        return True
    if spec in policy_specs:
        return True
    if "/" in spec:
        # 请求细化到 op：策略允许整个工具组，或明确列出该 op 时算覆盖
        tool = spec.split("/", 1)[0]
        return tool in policy_specs
    # 请求整个工具组：策略逐个列出该组全部 op 时也算覆盖
    registry = _tool_registry()
    ops = registry.get(spec)
    if ops:
        return all(f"{spec}/{op}" in policy_specs for op in ops)
    return False


def resolve_requested_scope(requested: Any, policy_specs: list[str]) -> list[str]:
    """把请求范围裁剪到管理员策略范围内；越界直接报错。

    - 留空 / ``*`` → 继承管理员策略允许的全部范围（密钥记录里写入具体范围；
      若策略本身是 ``*`` 则保持 ``*``）；
    - 条目必须真实存在且被策略覆盖，否则 ``scope_not_allowed`` / ``invalid_tool``。
    """
    specs = split_items(requested)
    if not specs or specs == [ALL_TOOLS]:
        return list(policy_specs)
    cleaned = validate_tool_specs(specs)
    result: list[str] = []
    for spec in cleaned:
        if not _policy_covers(spec, policy_specs):
            raise GuestKeyError(
                "scope_not_allowed",
                f"{spec} 不在管理员允许的范围内（当前允许：{', '.join(policy_specs)}）",
                403)
        if spec not in result:
            result.append(spec)
    if not result:
        raise GuestKeyError("invalid_tool", "allowed_tools 不能为空", 400)
    return result


# ---------------------------------------------------------------------------
# 密钥状态
# ---------------------------------------------------------------------------
def _token_equal(a: str, b: str) -> bool:
    try:
        return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
    except Exception:  # pragma: no cover
        return False


def _now() -> float:
    return time.time()


def key_status(record: dict[str, Any], policy: dict[str, Any] | None = None,
               now: float | None = None) -> dict[str, Any]:
    """评估一条临时密钥当前是否可用，返回 ``{ok, code, message}``。"""
    now = _now() if now is None else float(now)
    if record.get("revoked"):
        return {"ok": False, "code": "key_revoked", "message": "该密钥已被管理员撤销"}
    not_before = float(record.get("not_before") or 0)
    expires_at = float(record.get("expires_at") or 0)
    if now < not_before:
        return {"ok": False, "code": "key_not_yet_valid", "message": "该密钥尚未到生效时间"}
    if expires_at <= 0 or now >= expires_at:
        return {"ok": False, "code": "key_expired", "message": "该密钥已过期"}
    max_calls = int(record.get("max_calls") or 0)
    used = int(record.get("used_calls") or 0)
    if max_calls > 0 and used >= max_calls:
        return {"ok": False, "code": "quota_exceeded",
                "message": f"该密钥调用次数已用完（{used}/{max_calls}）"}
    return {"ok": True, "code": "active", "message": ""}


def _find_by_token(keys: list[dict[str, Any]], token: str) -> dict[str, Any] | None:
    found = None
    for record in keys:
        if not isinstance(record, dict):
            continue
        candidate = str(record.get("token") or "")
        if candidate and _token_equal(candidate, token):
            found = record
    return found


def _is_admin(token: str, section: dict[str, Any]) -> bool:
    result = False
    for item in _admin_tokens_from_section(section):
        result |= _token_equal(token, item)
    return result


def _admin_identity() -> dict[str, Any]:
    return {
        "type": "admin",
        "key_id": "admin",
        "name": "admin",
        "allowed_tools": [ALL_TOOLS],
        "max_calls": 0,
        "used_calls": 0,
        "remaining_calls": None,
    }


def _guest_identity(record: dict[str, Any]) -> dict[str, Any]:
    max_calls = int(record.get("max_calls") or 0)
    used = int(record.get("used_calls") or 0)
    return {
        "type": "guest",
        "key_id": str(record.get("id") or ""),
        "name": str(record.get("name") or ""),
        "allowed_tools": list(record.get("allowed_tools") or []),
        "max_calls": max_calls,
        "used_calls": used,
        "remaining_calls": max(0, max_calls - used) if max_calls > 0 else None,
        "not_before": float(record.get("not_before") or 0),
        "expires_at": float(record.get("expires_at") or 0),
    }


def resolve_request(token: str) -> dict[str, Any]:
    """HTTP 鉴权用：校验 token 并返回身份（不扣减调用次数）。

    返回 ``{"ok": True, "identity": {...}}`` 或
    ``{"ok": False, "code": "...", "message": "...", "http_status": N}``。
    """
    supplied = str(token or "").strip()
    if not supplied:
        return {"ok": False, "code": "unauthorized", "message": "缺少 Bearer 密钥",
                "http_status": 401}
    section = read_mcp_section()
    if _is_admin(supplied, section):
        return {"ok": True, "identity": _admin_identity()}
    keys = section.get(KEYS_KEY)
    record = _find_by_token(keys if isinstance(keys, list) else [], supplied)
    if record is None:
        return {"ok": False, "code": "invalid_key",
                "message": "密钥无效或已被删除", "http_status": 401}
    policy = normalize_policy(section.get(POLICY_KEY))
    status = key_status(record, policy)
    if not status["ok"]:
        return {"ok": False, "code": status["code"], "message": status["message"],
                "http_status": 401}
    return {"ok": True, "identity": _guest_identity(record)}


def authorize_call(token: str, tool: str, op: str) -> dict[str, Any]:
    """工具调用前的最终鉴权 + 原子扣减调用次数。

    返回 ``{"ok": True, "identity": {...}}`` 或
    ``{"ok": False, "code", "message", "http_status"}``。
    管理员密钥不扣次数；游客/临时密钥按「密钥范围 ∩ 管理员策略范围」判定工具权限。
    """
    supplied = str(token or "").strip()
    if not supplied:
        # 仅在密钥池为空（未启用鉴权）时才会走到这里，视为本地/开放访问
        return {"ok": True, "identity": {"type": "open", "key_id": "", "name": "",
                                         "allowed_tools": [ALL_TOOLS],
                                         "max_calls": 0, "used_calls": 0,
                                         "remaining_calls": None}}
    section = read_mcp_section()
    if _is_admin(supplied, section):
        return {"ok": True, "identity": _admin_identity()}
    token_text = supplied
    now = _now()

    def mutate(sec: dict[str, Any]) -> dict[str, Any]:
        keys = sec.get(KEYS_KEY)
        key_list = keys if isinstance(keys, list) else []
        record = _find_by_token(key_list, token_text)
        if record is None:
            return {"ok": False, "code": "invalid_key",
                    "message": "密钥无效或已被删除", "http_status": 401}
        policy = normalize_policy(sec.get(POLICY_KEY))
        status = key_status(record, policy, now)
        if not status["ok"]:
            return {"ok": False, "code": status["code"],
                    "message": status["message"], "http_status": 401}
        key_specs = record.get("allowed_tools") or []
        policy_specs = policy.get("allowed_tools") or []
        if not (scope_allows(key_specs, tool, op)
                and scope_allows(policy_specs, tool, op)):
            return {"ok": False, "code": "forbidden",
                    "message": f"该密钥无权调用 {tool}/{op}"
                               f"（密钥允许：{', '.join(map(str, key_specs)) or '无'}；"
                               f"管理员允许：{', '.join(map(str, policy_specs)) or '无'}）",
                    "http_status": 403}
        record["used_calls"] = int(record.get("used_calls") or 0) + 1
        record["last_used_at"] = round(now, 3)
        return {"ok": True, "identity": _guest_identity(record)}

    try:
        return update_mcp_section(mutate)
    except GuestKeyError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message,
                "http_status": exc.http_status}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": "internal",
                "message": f"配额扣减失败：{exc}", "http_status": 500}


# ---------------------------------------------------------------------------
# 创建 / 管理
# ---------------------------------------------------------------------------
def _as_number(value: Any, field: str, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise GuestKeyError("invalid_param", f"{field} 必须是数字", 400)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise GuestKeyError("invalid_param", f"{field} 必须是数字", 400) from exc


def create_guest_key(*, name: str = "", token: str | None = None,
                     allowed_tools: Any = None,
                     ttl_seconds: Any = None,
                     not_before: Any = None,
                     starts_in_seconds: Any = None,
                     expires_at: Any = None,
                     max_calls: Any = None,
                     created_via: str = "guest",
                     note: str = "") -> dict[str, Any]:
    """签发一条临时密钥（在配置锁内完成范围裁剪、时间窗裁剪、上限检查与落盘）。

    返回 ``{"key": 脱敏记录, "token": 明文密钥, "policy": 策略}``。
    """
    via = "admin" if created_via == "admin" else "guest"
    requested_name = str(name or "").strip()[:64]
    requested_token = str(token).strip() if token is not None else ""
    note_text = str(note or "").strip()[:200]
    if requested_token and len(requested_token) < 8:
        raise GuestKeyError("invalid_param", "自定义密钥至少 8 个字符", 400)

    def mutate(section: dict[str, Any]) -> dict[str, Any]:
        policy = normalize_policy(section.get(POLICY_KEY))
        if via == "guest" and not policy["enabled"]:
            raise GuestKeyError("guest_disabled",
                                "管理员未开放游客自助生成密钥", 403)
        scope = resolve_requested_scope(allowed_tools, policy["allowed_tools"])
        now = _now()
        min_ttl = float(policy["min_ttl_seconds"])
        max_ttl = float(policy["max_ttl_seconds"])
        default_ttl = float(policy["default_ttl_seconds"])

        start_raw = _as_number(not_before, "not_before")
        delay_raw = _as_number(starts_in_seconds, "starts_in_seconds")
        if start_raw is not None:
            start = start_raw
        elif delay_raw is not None:
            start = now + delay_raw
        else:
            start = now
        if start < now:
            start = now
        max_start = now + max_ttl - min_ttl
        if start > max_start:
            start = max(now, max_start)

        expire_raw = _as_number(expires_at, "expires_at")
        ttl_raw = _as_number(ttl_seconds, "ttl_seconds")
        if expire_raw is not None:
            ttl = expire_raw - start
        elif ttl_raw is not None:
            ttl = ttl_raw
        else:
            ttl = default_ttl
        # 有效期不得超过策略上限；同时也不得超过「从当前时刻起 max_ttl」
        ttl_cap = min(max_ttl, max(0.0, now + max_ttl - start))
        ttl = max(min_ttl, min(ttl_cap, ttl))
        if ttl < min_ttl or start + ttl <= now:
            raise GuestKeyError(
                "invalid_time_range",
                f"时间窗无效：生效时间 {start:.0f} / 过期时间 {start + ttl:.0f}"
                f"（最短有效期 {int(min_ttl)} 秒）", 400)
        expires = start + ttl

        max_cap = int(policy["max_calls"])
        if max_calls is None or max_calls == "":
            calls = int(policy["default_max_calls"])
        else:
            try:
                calls = int(float(max_calls))
            except (TypeError, ValueError) as exc:
                raise GuestKeyError("invalid_param", "max_calls 必须是整数", 400) from exc
        calls = max(1, min(max_cap, calls))

        keys = section.get(KEYS_KEY)
        key_list = [dict(item) for item in keys if isinstance(item, dict)] if isinstance(keys, list) else []
        active = 0
        for record in key_list:
            if record.get("revoked"):
                continue
            if float(record.get("expires_at") or 0) > now:
                active += 1
        if active >= int(policy["max_active_keys"]):
            raise GuestKeyError(
                "too_many_keys",
                f"同时有效的临时密钥已达上限（{policy['max_active_keys']} 把），"
                "请等待旧密钥过期或联系管理员清理", 429)

        pool = _admin_tokens_from_section(section)
        if requested_token:
            if requested_token in pool or _find_by_token(key_list, requested_token):
                raise GuestKeyError("duplicate_token", "该密钥已存在", 409)
            secret = requested_token
        else:
            secret = generate_token()
            while secret in pool or _find_by_token(key_list, secret):
                secret = generate_token()

        existing_ids = {str(record.get("id") or "") for record in key_list}
        key_id = "gk_" + secrets.token_hex(5)
        while key_id in existing_ids:
            key_id = "gk_" + secrets.token_hex(5)
        record = {
            "id": key_id,
            "name": requested_name or ("游客密钥" if via == "guest" else "临时密钥"),
            "token": secret,
            "created_at": round(now, 3),
            "not_before": round(start, 3),
            "expires_at": round(expires, 3),
            "allowed_tools": scope,
            "max_calls": calls,
            "used_calls": 0,
            "revoked": False,
            "revoked_at": 0,
            "created_via": via,
            "note": note_text,
            "last_used_at": 0,
        }
        key_list.append(record)
        section[KEYS_KEY] = key_list
        return {"record": dict(record), "policy": policy}

    result = update_mcp_section(mutate)
    record = result["record"]
    payload = sanitize_key(record, include_token=True)
    payload["token"] = record["token"]
    return {"key": payload, "token": record["token"], "policy": result["policy"]}


def create_guest_key_request(body: dict[str, Any], *, created_via: str = "guest") -> dict[str, Any]:
    """从 HTTP JSON / 表单字段解析并发起创建（游客只允许公开字段）。"""
    data = body if isinstance(body, dict) else {}
    via = "admin" if created_via == "admin" else "guest"
    allowed_fields = {"name", "allowed_tools", "ttl_seconds", "max_calls",
                      "starts_in_seconds", "not_before"}
    if via == "admin":
        allowed_fields |= {"expires_at", "token", "note"}
    kwargs: dict[str, Any] = {
        "name": str(data.get("name") or ""),
        "allowed_tools": data.get("allowed_tools"),
        "ttl_seconds": data.get("ttl_seconds"),
        "not_before": data.get("not_before"),
        "starts_in_seconds": data.get("starts_in_seconds"),
        "max_calls": data.get("max_calls"),
        "created_via": via,
    }
    if via == "admin":
        kwargs["expires_at"] = data.get("expires_at")
        kwargs["token"] = data.get("token")
        kwargs["note"] = data.get("note") or ""
    return create_guest_key(**kwargs)


def _mutate_keys(fn):
    """通用密钥列表修改：``fn(key_list, policy, now) -> result``。"""
    def mutate(section: dict[str, Any]) -> Any:
        policy = normalize_policy(section.get(POLICY_KEY))
        keys = section.get(KEYS_KEY)
        key_list = [dict(item) for item in keys if isinstance(item, dict)] if isinstance(keys, list) else []
        result = fn(key_list, policy, _now())
        section[KEYS_KEY] = key_list
        return result
    return update_mcp_section(mutate)


def set_guest_key_revoked(key_id: str, revoked: bool) -> dict[str, Any]:
    target = str(key_id or "").strip()

    def mutate(keys: list[dict[str, Any]], policy: dict[str, Any], now: float):
        for record in keys:
            if str(record.get("id") or "") == target:
                record["revoked"] = bool(revoked)
                record["revoked_at"] = round(now, 3) if revoked else 0
                return sanitize_key(record, include_token=True)
        raise GuestKeyError("not_found", "临时密钥不存在", 404)

    return _mutate_keys(mutate)


def reset_guest_key_usage(key_id: str) -> dict[str, Any]:
    target = str(key_id or "").strip()

    def mutate(keys: list[dict[str, Any]], policy: dict[str, Any], now: float):
        for record in keys:
            if str(record.get("id") or "") == target:
                record["used_calls"] = 0
                record["last_used_at"] = 0
                return sanitize_key(record, include_token=True)
        raise GuestKeyError("not_found", "临时密钥不存在", 404)

    return _mutate_keys(mutate)


def delete_guest_key(key_id: str) -> bool:
    target = str(key_id or "").strip()

    def mutate(keys: list[dict[str, Any]], policy: dict[str, Any], now: float):
        for index, record in enumerate(keys):
            if str(record.get("id") or "") == target:
                keys.pop(index)
                return True
        raise GuestKeyError("not_found", "临时密钥不存在", 404)

    return _mutate_keys(mutate)


def sanitize_key(record: dict[str, Any], *, include_token: bool = False) -> dict[str, Any]:
    """把临时密钥记录转成对外可展示的元数据（默认不包含明文 token）。"""
    policy = read_policy()
    status = key_status(record, policy)
    max_calls = int(record.get("max_calls") or 0)
    used = int(record.get("used_calls") or 0)
    payload: dict[str, Any] = {
        "id": str(record.get("id") or ""),
        "name": str(record.get("name") or ""),
        "created_at": float(record.get("created_at") or 0),
        "not_before": float(record.get("not_before") or 0),
        "expires_at": float(record.get("expires_at") or 0),
        "allowed_tools": list(record.get("allowed_tools") or []),
        "max_calls": max_calls,
        "used_calls": used,
        "remaining_calls": max(0, max_calls - used),
        "revoked": bool(record.get("revoked")),
        "revoked_at": float(record.get("revoked_at") or 0),
        "created_via": str(record.get("created_via") or "guest"),
        "note": str(record.get("note") or ""),
        "last_used_at": float(record.get("last_used_at") or 0),
        "status": status["code"],
        "status_message": status["message"],
    }
    if include_token:
        payload["token"] = str(record.get("token") or "")
    return payload


def list_guest_keys(*, include_tokens: bool = False) -> list[dict[str, Any]]:
    policy = read_policy()
    now = _now()
    items: list[dict[str, Any]] = []
    for record in read_guest_keys():
        item = sanitize_key(record, include_token=include_tokens)
        status = key_status(record, policy, now)
        item["status"] = status["code"]
        item["status_message"] = status["message"]
        items.append(item)
    items.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
    return items


def active_key_count() -> int:
    now = _now()
    count = 0
    for record in read_guest_keys():
        if record.get("revoked"):
            continue
        if float(record.get("expires_at") or 0) > now:
            count += 1
    return count


def public_policy_payload() -> dict[str, Any]:
    """游客自助页 / 公共 API 可见的策略摘要（不含敏感配置）。"""
    policy = read_policy()
    registry = _tool_registry()
    return {
        "enabled": bool(policy["enabled"]),
        "allowed_tools": list(policy["allowed_tools"]),
        "allow_all_tools": ALL_TOOLS in policy["allowed_tools"],
        "available_tools": sorted(registry),
        "min_ttl_seconds": policy["min_ttl_seconds"],
        "default_ttl_seconds": policy["default_ttl_seconds"],
        "max_ttl_seconds": policy["max_ttl_seconds"],
        "default_max_calls": policy["default_max_calls"],
        "max_calls": policy["max_calls"],
        "max_active_keys": policy["max_active_keys"],
        "active_keys": active_key_count(),
        "request_fields": {
            "name": "可选，密钥备注名",
            "allowed_tools": "可选，工具/操作列表；留空或 * 表示继承管理员允许的全部",
            "ttl_seconds": f"可选，有效期秒数（{policy['min_ttl_seconds']}–{policy['max_ttl_seconds']}）",
            "starts_in_seconds": "可选，延迟多少秒后生效（默认立即）",
            "max_calls": f"可选，最大调用次数（1–{policy['max_calls']}）",
        },
    }


def describe_identity(identity: dict[str, Any] | None) -> dict[str, Any]:
    """供 cn_help(op="whoami") 展示调用者身份与剩余配额。"""
    if not isinstance(identity, dict):
        return {"type": "local", "name": "local", "allowed_tools": [ALL_TOOLS]}
    return dict(identity)


# ---------------------------------------------------------------------------
# 路由逻辑（MCP 服务与 Web 后台共用）
# ---------------------------------------------------------------------------
def handle_guest_policy() -> tuple[int, dict[str, Any]]:
    return 200, public_policy_payload()


def handle_guest_create(body: Any) -> tuple[int, dict[str, Any]]:
    try:
        result = create_guest_key_request(body if isinstance(body, dict) else {},
                                          created_via="guest")
    except GuestKeyError as exc:
        return exc.http_status, exc.to_dict()
    except Exception as exc:  # noqa: BLE001
        return 500, {"ok": False, "error": "internal", "message": str(exc)}
    return 201, {
        "ok": True,
        "token": result["token"],
        "key": result["key"],
        "usage": {
            "endpoint": "/mcp",
            "header": f"Authorization: Bearer {result['token']}",
            "note": "密钥仅在本次响应中返回明文，请妥善保存。",
        },
    }


def handle_guest_me(token: str) -> tuple[int, dict[str, Any]]:
    supplied = str(token or "").strip()
    if not supplied:
        return 401, {"ok": False, "error": "unauthorized", "message": "缺少 Bearer 密钥"}
    section = read_mcp_section()
    if _is_admin(supplied, section):
        return 200, {"ok": True, "identity": _admin_identity(),
                     "key": None, "note": "管理员固定密钥（全量权限，不限额）"}
    keys = section.get(KEYS_KEY)
    record = _find_by_token(keys if isinstance(keys, list) else [], supplied)
    if record is None:
        return 401, {"ok": False, "error": "invalid_key",
                     "message": "密钥无效或已被删除"}
    policy = normalize_policy(section.get(POLICY_KEY))
    status = key_status(record, policy)
    if not status["ok"]:
        return 401, {"ok": False, "error": status["code"],
                     "message": status["message"]}
    return 200, {
        "ok": True,
        "identity": _guest_identity(record),
        "key": sanitize_key(record, include_token=False),
    }


def _require_admin_token(token: str) -> tuple[bool, dict[str, Any]]:
    supplied = str(token or "").strip()
    if not supplied:
        return False, {"ok": False, "error": "unauthorized",
                       "message": "需要管理员 Bearer 密钥"}
    section = read_mcp_section()
    if not _is_admin(supplied, section):
        return False, {"ok": False, "error": "forbidden",
                       "message": "仅管理员密钥可访问该接口"}
    return True, {}


def handle_admin_guest_keys(token: str) -> tuple[int, dict[str, Any]]:
    ok, error = _require_admin_token(token)
    if not ok:
        return 401 if error.get("error") == "unauthorized" else 403, error
    policy = read_policy()
    return 200, {
        "ok": True,
        "policy": policy,
        "active_keys": active_key_count(),
        "keys": list_guest_keys(include_tokens=True),
    }


def handle_admin_guest_create(token: str, body: Any) -> tuple[int, dict[str, Any]]:
    ok, error = _require_admin_token(token)
    if not ok:
        return 401 if error.get("error") == "unauthorized" else 403, error
    try:
        result = create_guest_key_request(body if isinstance(body, dict) else {},
                                          created_via="admin")
    except GuestKeyError as exc:
        return exc.http_status, exc.to_dict()
    except Exception as exc:  # noqa: BLE001
        return 500, {"ok": False, "error": "internal", "message": str(exc)}
    return 201, {"ok": True, "token": result["token"], "key": result["key"]}


def handle_admin_guest_action(token: str, key_id: str,
                              action: str, body: Any = None) -> tuple[int, dict[str, Any]]:
    ok, error = _require_admin_token(token)
    if not ok:
        return 401 if error.get("error") == "unauthorized" else 403, error
    data = body if isinstance(body, dict) else {}
    try:
        if action == "revoke":
            revoked = _as_bool(data.get("revoked", True), True)
            key = set_guest_key_revoked(key_id, revoked)
        elif action == "reset":
            key = reset_guest_key_usage(key_id)
        elif action == "delete":
            delete_guest_key(key_id)
            return 200, {"ok": True, "deleted": str(key_id)}
        else:
            return 400, {"ok": False, "error": "invalid_action",
                         "message": f"未知操作：{action}"}
    except GuestKeyError as exc:
        return exc.http_status, exc.to_dict()
    return 200, {"ok": True, "key": key}


def handle_admin_get_policy(token: str) -> tuple[int, dict[str, Any]]:
    ok, error = _require_admin_token(token)
    if not ok:
        return 401 if error.get("error") == "unauthorized" else 403, error
    return 200, {"ok": True, "policy": read_policy()}


def handle_admin_save_policy(token: str, patch: Any) -> tuple[int, dict[str, Any]]:
    ok, error = _require_admin_token(token)
    if not ok:
        return 401 if error.get("error") == "unauthorized" else 403, error
    try:
        policy = save_policy(patch if isinstance(patch, dict) else {})
    except GuestKeyError as exc:
        return exc.http_status, exc.to_dict()
    return 200, {"ok": True, "policy": policy}


def mount(app) -> None:
    """把游客自助与管理员管理路由注册到 FastMCP（HTTP 模式）。

    游客路由：``GET /__guest/policy``、``POST /__guest/keys``、
    ``GET /__guest/me``；管理员路由：``/__admin/guest/*``（需管理员 Bearer）。
    """
    try:
        from starlette.responses import JSONResponse
    except ImportError:  # pragma: no cover - 无 starlette 时降级
        return

    from .auth import bearer_from_headers

    async def _read_body(request) -> Any:  # noqa: ANN001
        try:
            return await request.json()
        except Exception:  # noqa: BLE001
            try:
                form = await request.form()
                return dict(form)
            except Exception:  # noqa: BLE001
                return {}

    @app.custom_route("/__guest/policy", methods=["GET"])
    async def _guest_policy(request):  # noqa: ANN001
        status, payload = handle_guest_policy()
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__guest/keys", methods=["POST"])
    async def _guest_create(request):  # noqa: ANN001
        body = await _read_body(request)
        status, payload = handle_guest_create(body)
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__guest/me", methods=["GET"])
    async def _guest_me(request):  # noqa: ANN001
        token = bearer_from_headers(request.headers) or ""
        status, payload = handle_guest_me(token)
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__admin/guest/keys", methods=["GET"])
    async def _admin_list(request):  # noqa: ANN001
        token = bearer_from_headers(request.headers) or ""
        status, payload = handle_admin_guest_keys(token)
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__admin/guest/keys", methods=["POST"])
    async def _admin_create(request):  # noqa: ANN001
        token = bearer_from_headers(request.headers) or ""
        body = await _read_body(request)
        status, payload = handle_admin_guest_create(token, body)
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__admin/guest/keys/{key_id}/{action}",
                      methods=["POST", "DELETE"])
    async def _admin_action(request):  # noqa: ANN001
        token = bearer_from_headers(request.headers) or ""
        key_id = request.path_params.get("key_id", "")
        action = request.path_params.get("action", "")
        if request.method == "DELETE":
            action = "delete"
        body = await _read_body(request)
        status, payload = handle_admin_guest_action(token, key_id, action, body)
        return JSONResponse(payload, status_code=status)

    @app.custom_route("/__admin/guest/policy", methods=["GET", "PUT", "POST"])
    async def _admin_policy(request):  # noqa: ANN001
        token = bearer_from_headers(request.headers) or ""
        if request.method == "GET":
            status, payload = handle_admin_get_policy(token)
        else:
            body = await _read_body(request)
            status, payload = handle_admin_save_policy(token, body)
        return JSONResponse(payload, status_code=status)
