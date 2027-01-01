# -*- coding: utf-8 -*-
"""游客 / 临时密钥：策略、时间窗、范围、配额、中间件与路由逻辑测试。"""
from __future__ import annotations

import asyncio
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[2]
for _path in (str(_ROOT), str(_ROOT / "mcp")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

store_mod = importlib.import_module("app.store")
guest = importlib.import_module("cfergo_mcp.guest")
auth = importlib.import_module("cfergo_mcp.auth")

ADMIN_TOKEN = "admin-token-123456"


class GuestBase(unittest.TestCase):
    """每个用例独立的临时配置目录与可控时钟。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(store_mod, "_config_dir",
                                    return_value=Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.clock = 1_700_000_000.0
        clock_patch = mock.patch.object(guest, "_now",
                                        side_effect=lambda: self.clock)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)
        cfg = {
            "mcp_server": {
                "auth_tokens": [ADMIN_TOKEN],
                "guest_policy": {
                    "enabled": True,
                    "allowed_tools": ["cn_help", "cn_codec"],
                    "min_ttl_seconds": 10,
                    "default_ttl_seconds": 30,
                    "max_ttl_seconds": 60,
                    "default_max_calls": 2,
                    "max_calls": 5,
                    "max_active_keys": 3,
                },
                "guest_keys": [],
            }
        }
        (Path(self.tmp.name) / "config.json").write_text(
            json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


class TestGuestPolicy(GuestBase):
    def test_defaults(self) -> None:
        policy = guest.normalize_policy(None)
        self.assertEqual(policy["allowed_tools"], ["cn_help"])
        self.assertTrue(policy["enabled"])
        self.assertGreater(policy["max_ttl_seconds"], policy["min_ttl_seconds"])

    def test_clamping(self) -> None:
        policy = guest.normalize_policy({
            "enabled": "false",
            "min_ttl_seconds": 100,
            "default_ttl_seconds": 10,
            "max_ttl_seconds": 50,
            "max_calls": 3,
            "default_max_calls": 99,
            "max_active_keys": 0,
            "allowed_tools": "cn_codec, bogus-name, cn_codec/base64_encrypt",
        })
        self.assertFalse(policy["enabled"])
        self.assertEqual(policy["min_ttl_seconds"], 100)
        self.assertEqual(policy["max_ttl_seconds"], 100)
        self.assertEqual(policy["default_ttl_seconds"], 100)
        self.assertEqual(policy["max_calls"], 3)
        self.assertEqual(policy["default_max_calls"], 3)
        self.assertEqual(policy["max_active_keys"], 1)
        self.assertEqual(policy["allowed_tools"],
                         ["cn_codec", "cn_codec/base64_encrypt"])

    def test_split_and_wildcard(self) -> None:
        self.assertEqual(guest.split_items("cn_a\ncn_b, cn_a"), ["cn_a", "cn_b"])
        self.assertEqual(guest.normalize_tool_specs("cn_a, * , cn_b"), ["*"])
        self.assertEqual(guest.normalize_tool_specs(["cn_codec/base64_encrypt"]),
                         ["cn_codec/base64_encrypt"])

    def test_save_policy_validates_tools(self) -> None:
        policy = guest.save_policy({"allowed_tools": ["cn_codec/base64_encrypt"]})
        self.assertEqual(policy["allowed_tools"], ["cn_codec/base64_encrypt"])
        with self.assertRaises(guest.GuestKeyError) as cm:
            guest.save_policy({"allowed_tools": ["cn_not_a_tool"]})
        self.assertEqual(cm.exception.code, "invalid_tool")
        with self.assertRaises(guest.GuestKeyError) as cm:
            guest.save_policy({"allowed_tools": []})
        self.assertEqual(cm.exception.code, "invalid_tool")


class TestGuestKeys(GuestBase):
    def test_guest_create_clamped(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"],
            ttl_seconds=9999, max_calls=999)
        key = result["key"]
        self.assertEqual(key["allowed_tools"], ["cn_codec"])
        self.assertEqual(key["max_calls"], 5)
        self.assertAlmostEqual(key["expires_at"] - key["not_before"], 60)
        self.assertEqual(key["used_calls"], 0)
        self.assertTrue(result["token"])
        self.assertEqual(result["key"]["token"], result["token"])

    def test_scope_outside_policy_rejected(self) -> None:
        with self.assertRaises(guest.GuestKeyError) as cm:
            guest.create_guest_key(created_via="guest", allowed_tools=["cn_web"])
        self.assertEqual(cm.exception.code, "scope_not_allowed")

    def test_scope_inherit_and_wildcard(self) -> None:
        first = guest.create_guest_key(created_via="guest")
        self.assertEqual(first["key"]["allowed_tools"], ["cn_help", "cn_codec"])
        second = guest.create_guest_key(created_via="guest", allowed_tools="*")
        self.assertEqual(second["key"]["allowed_tools"], ["cn_help", "cn_codec"])

    def test_guest_disabled_admin_still_allowed(self) -> None:
        guest.save_policy({"enabled": False})
        with self.assertRaises(guest.GuestKeyError) as cm:
            guest.create_guest_key(created_via="guest")
        self.assertEqual(cm.exception.code, "guest_disabled")
        result = guest.create_guest_key(created_via="admin")
        self.assertEqual(result["key"]["created_via"], "admin")

    def test_max_active_keys(self) -> None:
        guest.save_policy({"max_active_keys": 1})
        guest.create_guest_key(created_via="guest")
        with self.assertRaises(guest.GuestKeyError) as cm:
            guest.create_guest_key(created_via="guest")
        self.assertEqual(cm.exception.code, "too_many_keys")

    def test_op_level_scope(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec/base64_encrypt"])
        self.assertEqual(result["key"]["allowed_tools"],
                         ["cn_codec/base64_encrypt"])
        self.assertTrue(guest.authorize_call(
            result["token"], "cn_codec", "base64_encrypt")["ok"])
        denied = guest.authorize_call(
            result["token"], "cn_codec", "caesar_encrypt")
        self.assertEqual(denied["code"], "forbidden")

    def test_not_before_clamped(self) -> None:
        result = guest.create_guest_key(
            created_via="admin", starts_in_seconds=99999, ttl_seconds=30)
        key = result["key"]
        self.assertLessEqual(key["not_before"], key["expires_at"])
        self.assertAlmostEqual(key["expires_at"] - self.clock, 60)


class TestGuestAuthorization(GuestBase):
    def test_admin_full(self) -> None:
        result = guest.authorize_call(
            ADMIN_TOKEN, "cn_codec", "base64_encrypt")
        self.assertTrue(result["ok"])
        self.assertEqual(result["identity"]["type"], "admin")

    def test_quota_and_permission(self) -> None:
        first = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"], max_calls=2)
        token = first["token"]
        self.assertTrue(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["ok"])
        self.assertEqual(guest.authorize_call(
            token, "cn_help", "list")["code"], "forbidden")
        second = guest.authorize_call(token, "cn_codec", "base64_encrypt")
        self.assertTrue(second["ok"])
        self.assertEqual(second["identity"]["used_calls"], 2)
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "quota_exceeded")
        # 被拒绝的越权调用不扣次数
        other = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"], max_calls=1)
        self.assertEqual(guest.authorize_call(
            other["token"], "cn_help", "list")["code"], "forbidden")
        self.assertTrue(guest.authorize_call(
            other["token"], "cn_codec", "base64_encrypt")["ok"])

    def test_time_window(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"],
            starts_in_seconds=20)
        token = result["token"]
        self.assertEqual(guest.resolve_request(token)["code"],
                         "key_not_yet_valid")
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "key_not_yet_valid")
        self.clock += 21
        self.assertTrue(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["ok"])
        self.clock += 61
        self.assertEqual(guest.resolve_request(token)["code"], "key_expired")
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "key_expired")

    def test_revoke_and_policy_narrowing(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"])
        token = result["token"]
        key_id = result["key"]["id"]
        guest.set_guest_key_revoked(key_id, True)
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "key_revoked")
        guest.set_guest_key_revoked(key_id, False)
        self.assertTrue(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["ok"])
        guest.save_policy({"allowed_tools": ["cn_help"]})
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "forbidden")

    def test_reset_usage_and_delete(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"], max_calls=1)
        token = result["token"]
        key_id = result["key"]["id"]
        self.assertTrue(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["ok"])
        self.assertEqual(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["code"], "quota_exceeded")
        guest.reset_guest_key_usage(key_id)
        self.assertTrue(guest.authorize_call(
            token, "cn_codec", "base64_encrypt")["ok"])
        guest.delete_guest_key(key_id)
        self.assertEqual(guest.resolve_request(token)["code"], "invalid_key")


class _Inner:
    """记录到达的 ASGI scope 以便断言写入的身份。"""

    def __init__(self) -> None:
        self.scopes: list[dict] = []

    async def __call__(self, scope, receive, send) -> None:
        self.scopes.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def _middleware_status(mw, path: str, token: str | None) -> int:
    headers = ([(b"authorization", ("Bearer " + token).encode())]
               if token else [])
    sent = []

    async def send(message):
        sent.append(message)

    await mw({"type": "http", "path": path, "headers": headers,
              "method": "GET"}, None, send)
    return sent[0]["status"]


class TestBearerMiddleware(GuestBase):
    def test_paths_and_identities(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"], max_calls=3)
        token = result["token"]
        inner = _Inner()
        mw = auth.BearerAuthMiddleware(inner, tokens=[ADMIN_TOKEN])
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", token)), 200)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/__health", token)), 403)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/__admin/guest/keys", token)), 403)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/__health", ADMIN_TOKEN)), 200)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", "bad-token")), 401)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", None)), 401)
        # 游客自助路由无需预置 Bearer
        self.assertEqual(asyncio.run(_middleware_status(mw, "/__guest/keys", None)), 200)
        self.assertEqual(asyncio.run(_middleware_status(mw, "/__guest/policy", None)), 200)
        # 身份写入 scope.state
        guest_scopes = [s for s in inner.scopes
                        if (s.get("state") or {}).get("cfergo_auth")]
        self.assertTrue(guest_scopes)
        self.assertEqual(guest_scopes[0]["state"]["cfergo_auth"]["type"], "guest")
        self.assertEqual(guest_scopes[0]["state"]["cfergo_auth"]["key_id"],
                         result["key"]["id"])

    def test_expired_key_rejected(self) -> None:
        result = guest.create_guest_key(
            created_via="guest", allowed_tools=["cn_codec"], ttl_seconds=10)
        mw = auth.BearerAuthMiddleware(_Inner(), tokens=[ADMIN_TOKEN])
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", result["token"])), 200)
        self.clock += 11
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", result["token"])), 401)

    def test_empty_admin_pool_passthrough(self) -> None:
        mw = auth.BearerAuthMiddleware(_Inner(), tokens=[])
        self.assertEqual(asyncio.run(_middleware_status(mw, "/mcp", None)), 200)


class TestGuestHandlers(GuestBase):
    def test_guest_and_admin_handlers(self) -> None:
        status, payload = guest.handle_guest_create({
            "name": "t", "allowed_tools": ["cn_codec"], "max_calls": 1})
        self.assertEqual(status, 201)
        token = payload["token"]
        status, me = guest.handle_guest_me(token)
        self.assertEqual(status, 200)
        self.assertEqual(me["identity"]["type"], "guest")
        self.assertEqual(me["key"]["used_calls"], 0)

        status, denied = guest.handle_admin_guest_keys(token)
        self.assertEqual(status, 403)
        status, listed = guest.handle_admin_guest_keys(ADMIN_TOKEN)
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["keys"]), 1)
        self.assertEqual(listed["keys"][0]["token"], token)

        status, created = guest.handle_admin_guest_create(
            ADMIN_TOKEN, {"name": "a", "allowed_tools": "cn_help",
                          "ttl_seconds": 20, "max_calls": 3})
        self.assertEqual(status, 201)
        self.assertEqual(created["key"]["allowed_tools"], ["cn_help"])
        key_id = created["key"]["id"]

        status, revoked = guest.handle_admin_guest_action(
            ADMIN_TOKEN, key_id, "revoke", {})
        self.assertEqual(status, 200)
        self.assertTrue(revoked["key"]["revoked"])
        status, _ = guest.handle_admin_guest_action(
            ADMIN_TOKEN, key_id, "delete", {})
        self.assertEqual(status, 200)

        status, policy = guest.handle_admin_save_policy(
            ADMIN_TOKEN, {"max_calls": 7})
        self.assertEqual(status, 200)
        self.assertEqual(policy["policy"]["max_calls"], 7)

    def test_guest_create_respects_disabled_policy_and_limits(self) -> None:
        guest.save_policy({"enabled": False})
        status, payload = guest.handle_guest_create({})
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"], "guest_disabled")
        guest.save_policy({"enabled": True, "allowed_tools": ["cn_help"]})
        status, payload = guest.handle_guest_create(
            {"allowed_tools": ["cn_codec"]})
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"], "scope_not_allowed")

    def test_me_rejects_unusable_key(self) -> None:
        result = guest.create_guest_key(
            created_via="admin", allowed_tools=["cn_codec"],
            starts_in_seconds=20)
        status, payload = guest.handle_guest_me(result["token"])
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "key_not_yet_valid")
        self.clock += 60
        status, payload = guest.handle_guest_me(result["token"])
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"], "key_expired")


if __name__ == "__main__":
    unittest.main()
