# -*- coding: utf-8 -*-
"""契约测试：op 声明与 lib 真实签名一致、命名唯一、文档字段完整。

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

# 模块名以数字开头（28zenro_mcp），不能用 from 语法，改用 importlib 动态导入。
import importlib
_contract = importlib.import_module("28zenro_mcp.contract")
_ops = importlib.import_module("28zenro_mcp.ops")
RISKS = _contract.RISKS
TYPES = _contract.TYPES
audit = _contract.audit
validate = _contract.validate
ToolError = importlib.import_module("28zenro_mcp.envelope").ToolError
GROUPS = _ops.GROUPS
IMPORT_ERRORS = _ops.IMPORT_ERRORS
total_ops = _ops.total_ops


class TestGroupShape(unittest.TestCase):
    def test_no_import_errors(self) -> None:
        self.assertEqual(IMPORT_ERRORS, {}, "有工具组导入失败")

    def test_group_names(self) -> None:
        names = [group.name for group in GROUPS]
        self.assertEqual(len(names), len(set(names)), "工具名重复")
        for name in names:
            self.assertTrue(name.startswith("cn_"), name)
        expected = {"cn_help", "cn_codec", "cn_data", "cn_crypto", "cn_image",
                    "cn_web", "cn_requester", "cn_scan", "cn_attack", "cn_llm",
                    "cn_misc"}
        expected |= {"cn_plugin", "cn_sqlmap", "cn_trufflehog", "cn_oneforall",
                     "cn_flaskcookie", "cn_filesensor"}
        self.assertEqual(set(names), expected)

    def test_op_counts(self) -> None:
        self.assertGreaterEqual(len(GROUPS), 16)
        self.assertGreaterEqual(total_ops(), 270, "op 覆盖过少")

    def test_every_op_documented(self) -> None:
        for group in GROUPS:
            for spec in group.ops:
                self.assertTrue(spec.summary, f"{group.name}/{spec.name} 缺 summary")
                self.assertTrue(spec.returns, f"{group.name}/{spec.name} 缺 returns")
                self.assertIn(spec.risk, RISKS)
                self.assertTrue(spec.module, f"{group.name}/{spec.name} 缺 module")
                for param in spec.params:
                    self.assertIn(param.type, TYPES)
                    if not param.required:
                        self.assertTrue(param.has_default(),
                                        f"{group.name}/{spec.name}.{param.name} "
                                        "既非必填又没有默认值")
                    self.assertTrue(param.desc,
                                    f"{group.name}/{spec.name}.{param.name} 缺说明")


class TestAudit(unittest.TestCase):
    def test_contract_matches_lib_signatures(self) -> None:
        issues = audit(GROUPS)
        self.assertEqual(issues, [], json.dumps(issues, ensure_ascii=False, indent=2))


class TestSchema(unittest.TestCase):
    def test_schema_is_json_serializable(self) -> None:
        for group in GROUPS:
            payload = group.schema()
            text = json.dumps(payload, ensure_ascii=False)
            self.assertIn(group.name, text)

    def test_tool_description_sane(self) -> None:
        for group in GROUPS:
            description = group.tool_description()
            self.assertLessEqual(len(description), 3300)
            self.assertIn(group.name, description)
            for spec in group.ops:
                self.assertIn(spec.name, description)


class TestDependencyAndExamples(unittest.TestCase):
    def test_sdk_major_is_pinned(self) -> None:
        """代码用 1.x 的 FastMCP API；装到 2.x 会在导入期直接崩。"""
        text = (_MCP_DIR / "requirements.txt").read_text(encoding="utf-8")
        line = next(l for l in text.splitlines()
                    if l.strip().startswith("mcp") and ">=" in l)
        self.assertIn("<2", line, f"MCP SDK 未锁定 1.x：{line}")

    def test_documented_examples_are_valid(self) -> None:
        """契约里的 example 必须能过参数校验，否则 Agent 照抄就会被拒。"""
        for group in GROUPS:
            for spec in group.ops:
                if spec.example is None:
                    continue
                with self.subTest(op=f"{group.name}/{spec.name}"):
                    validate(spec, spec.example)

    def test_sqlmap_technique_allows_composite(self) -> None:
        """文档写 BEU 可组合，契约就不能用单选 choices 把它拒掉。"""
        group = next(g for g in GROUPS if g.name == "cn_sqlmap")
        spec = group.op("scan")
        assert spec is not None
        param = next(p for p in spec.params if p.name == "technique")
        self.assertEqual(param.coerce("BEU"), "BEU")
        self.assertEqual(param.coerce("beu"), "beu")
        sqlmap = importlib.import_module("28zenro_mcp.pluginkit.sqlmap")
        self.assertEqual(sqlmap._normalize_technique("beu"), "BEU")
        with self.assertRaises(ToolError):
            sqlmap._normalize_technique("BEUX")


if __name__ == "__main__":
    unittest.main(verbosity=2)
