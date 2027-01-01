# -*- coding: utf-8 -*-
"""第三方插件封装层测试：发现、适配器、安全约束、原生回退。

    python -m unittest discover -s mcp/tests -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parent.parent
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

# 模块名以数字开头（cfergo_mcp），不能用 from 语法，改用 importlib 动态导入。
import importlib
Settings = importlib.import_module("cfergo_mcp.bootstrap").Settings
Ctx = importlib.import_module("cfergo_mcp.contract").Ctx
run_op = importlib.import_module("cfergo_mcp.contract").run_op
_envelope = importlib.import_module("cfergo_mcp.envelope")
ToolError = _envelope.ToolError
mask_command_args = _envelope.mask_command_args
GROUPS = importlib.import_module("cfergo_mcp.ops").GROUPS
_runtime = importlib.import_module("cfergo_mcp.pluginkit.runtime")
PLUGINS = _runtime.PLUGINS
get_plugin = _runtime.get_plugin
run_plugin = _runtime.run_plugin

INDEX = {group.name: group for group in GROUPS}
CTX = Ctx(settings=Settings())


def call(tool: str, op: str, params=None) -> dict:
    return run_op(INDEX[tool], op, params or {}, CTX)


class TestDiscovery(unittest.TestCase):
    def test_expected_plugins_found(self) -> None:
        for key in ("sqlmap", "oneforall", "flaskcookie", "filesensor"):
            self.assertIn(key, PLUGINS, f"未发现插件 {key}")
            self.assertTrue(PLUGINS[key].available,
                            f"插件 {key} 入口不存在：{PLUGINS[key].entry}")
        # trufflehog.exe 是大体积二进制，不入库；存在时才要求被发现
        th_entry = _runtime.PLUGINS_ROOT / "trufflehog" / "trufflehog.exe"
        if th_entry.exists():
            self.assertIn("trufflehog", PLUGINS)
            self.assertTrue(PLUGINS["trufflehog"].available)

    def test_plugin_groups_registered(self) -> None:
        for name in ("cn_plugin", "cn_sqlmap", "cn_trufflehog", "cn_oneforall",
                     "cn_flaskcookie", "cn_filesensor"):
            self.assertIn(name, INDEX)
            self.assertTrue(INDEX[name].ops, f"{name} 没有 op")

    def test_plugin_metadata(self) -> None:
        sqlmap = PLUGINS["sqlmap"]
        self.assertEqual(sqlmap.kind, "python")
        self.assertEqual(sqlmap.entry.name, "sqlmap.py")
        self.assertTrue(sqlmap.cwd.is_dir())
        if "trufflehog" in PLUGINS:
            trufflehog = PLUGINS["trufflehog"]
            self.assertEqual(trufflehog.kind, "binary")

    def test_list_op(self) -> None:
        payload = call("cn_plugin", "list")
        self.assertTrue(payload["ok"])
        data = payload["data"]
        self.assertEqual(data["count"], len(PLUGINS))
        self.assertEqual(data["missing"], [])
        keys = {item["key"] for item in data["plugins"]}
        self.assertIn("sqlmap", keys)


class TestSafety(unittest.TestCase):
    def test_no_shell_interpolation(self) -> None:
        """参数是数组逐个透传，含空格/元字符的单个参数不会被拆开。"""
        plugin = get_plugin("sqlmap")
        argv = plugin.command(["a b", "$(whoami)", "; rm -rf /"])
        self.assertEqual(argv[-3:], ["a b", "$(whoami)", "; rm -rf /"])
        self.assertIsInstance(argv, list)

    def test_string_args_rejected(self) -> None:
        plugin = get_plugin("sqlmap")
        with self.assertRaises(ToolError):
            run_plugin(plugin, "filesystem /tmp --json")  # type: ignore[arg-type]

    def test_nul_rejected(self) -> None:
        plugin = get_plugin("sqlmap")
        with self.assertRaises(ToolError):
            run_plugin(plugin, ["a\x00b"], timeout=5)

    def test_command_args_are_masked_for_echo(self) -> None:
        argv = ["-u", "http://x/?a=1", "--cookie", "session=SECRET",
                "--data=id=1&token=SECRET", "--proxy", "http://user:pw@h",
                "--batch"]
        masked = mask_command_args(argv)
        self.assertEqual(masked[3], "***")
        self.assertEqual(masked[4], "--data=***")
        self.assertEqual(masked[5], "--proxy")
        self.assertEqual(masked[6], "***")
        self.assertEqual(masked[-1], "--batch")
        self.assertNotIn("SECRET", " ".join(masked))
        self.assertNotIn("pw", " ".join(masked))
        # 原始列表不能被就地修改（要原样交给子进程）。
        self.assertEqual(argv[3], "session=SECRET")

    def test_short_flags_are_case_sensitive(self) -> None:
        """大写 -D/-C/-T 是 sqlmap 的安全参数，不得被误打成 ***。

        小写 -c/-s/-d 才是敏感值（flaskcookie 的 cookie/secret、sqlmap 的
        数据库连接串）。历史 bug：统一 .lower() 后把 -D mydb 误伤。
        """
        safe = ["-u", "http://x/?id=1", "-D", "mydb", "-T", "users",
                "-C", "id,pass"]
        self.assertEqual(mask_command_args(safe), safe)

        secret = ["decode", "-c", "session=SECRET", "-s", "mysecret"]
        self.assertEqual(mask_command_args(secret),
                         ["decode", "-c", "***", "-s", "***"])
        self.assertEqual(secret[2], "session=SECRET")  # 原列表未改

    def test_plugin_result_masks_command_echo(self) -> None:
        plugin = get_plugin("sqlmap")
        run = _runtime.RunResult(
            command=[sys.executable, str(plugin.entry), "--cookie",
                     "session=SECRET", "-u", "http://example.com/?id=1"],
            returncode=0, stdout="", stderr="", duration_ms=1.0,
        )
        payload = _runtime.plugin_result(run, plugin)
        self.assertNotIn("SECRET", json.dumps(payload, ensure_ascii=False))
        self.assertIn("***", payload["command"])

    def test_unknown_plugin(self) -> None:
        payload = call("cn_plugin", "run", {"plugin": "../evil", "args": ["x"]})
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "invalid_param")
        self.assertIn("hint", payload["error"])

    def test_missing_plugin_param(self) -> None:
        payload = call("cn_plugin", "info", {})
        self.assertEqual(payload["error"]["code"], "missing_param")

    def test_stdin_isolated_by_default(self) -> None:
        """默认 DEVNULL：sqlmap 会读 stdin 等回车，不能让它吃到父进程输入。"""
        payload = call("cn_plugin", "run",
                       {"plugin": "sqlmap", "args": ["--version"],
                        "max_seconds": 120})
        self.assertTrue(payload["ok"], payload)
        self.assertIsNotNone(payload["data"]["returncode"])


class TestAdapters(unittest.TestCase):
    def _require_plugin_result(self, payload: dict) -> None:
        """可选插件依赖缺失时跳过；其它失败仍算失败。"""
        if not payload.get("ok") and (payload.get("error") or {}).get("code") == "unsupported":
            self.skipTest((payload.get("error") or {}).get("message", "插件依赖缺失"))
        self.assertTrue(payload.get("ok"), payload)

    def test_trufflehog_version(self) -> None:
        if "trufflehog" not in PLUGINS:
            self.skipTest("trufflehog.exe 未安装（大体积二进制不入库）")
        payload = call("cn_trufflehog", "version")
        self._require_plugin_result(payload)
        self.assertIn("trufflehog", payload["data"]["version"])

    def test_sqlmap_version_and_tamper(self) -> None:
        version = call("cn_sqlmap", "version")
        self.assertTrue(version["ok"])
        self.assertRegex(version["data"]["version"], r"\d+\.\d+\.\d+")
        tampers = call("cn_sqlmap", "tamper_list", {"keyword": "between"})
        self.assertTrue(tampers["ok"])
        self.assertIn("between", tampers["data"]["scripts"])

    def test_oneforall_version(self) -> None:
        payload = call("cn_oneforall", "version")
        self._require_plugin_result(payload)
        self.assertRegex(payload["data"]["version"], r"\d+\.\d+\.\d+")

    def test_filesensor_version(self) -> None:
        payload = call("cn_filesensor", "version")
        self._require_plugin_result(payload)
        self.assertEqual(payload["data"]["version"], "0.2")

    def test_flaskcookie_roundtrip(self) -> None:
        structure = {"user": "admin", "role": "admin"}
        encoded = call("cn_flaskcookie", "encode",
                       {"secret": "dev-secret", "structure": structure})
        self._require_plugin_result(encoded)
        cookie = encoded["data"]["cookie"]
        self.assertTrue(cookie)
        decoded = call("cn_flaskcookie", "decode",
                       {"secret": "dev-secret", "cookie": cookie})
        self._require_plugin_result(decoded)
        self.assertEqual(decoded["data"]["value"], structure)

    def test_flaskcookie_decode_rejects_bad_secret(self) -> None:
        encoded = call("cn_flaskcookie", "encode",
                       {"secret": "right", "structure": {"a": 1}})
        self._require_plugin_result(encoded)
        cookie = encoded["data"]["cookie"]
        payload = call("cn_flaskcookie", "decode",
                       {"secret": "wrong", "cookie": cookie})
        self.assertFalse(payload["ok"])
        self.assertIn(payload["error"]["code"], ("lib_error", "plugin_exit"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
