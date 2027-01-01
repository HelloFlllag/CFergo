# -*- coding: utf-8 -*-
"""Bearer 鉴权密钥池的单元测试（不依赖网络 / Qt）。"""
from __future__ import annotations

import asyncio
import importlib
import sys
import unittest
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parents[1]
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))
auth = importlib.import_module("cfergo_mcp.auth")


async def _inner(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def _status(mw, token: str | None) -> int:
    headers = ([(b"authorization", ("Bearer " + token).encode())]
               if token else [])
    sent = []

    async def send(message):
        sent.append(message)

    await mw({"type": "http", "headers": headers}, None, send)
    return sent[0]["status"]


class TestTokenPool(unittest.TestCase):
    def test_generate_token_url_safe(self) -> None:
        token = auth.generate_token()
        self.assertGreaterEqual(len(token), 40)
        self.assertTrue(token.isascii())

    def test_normalize_pool_dedup_order(self) -> None:
        self.assertEqual(
            auth.normalize_pool(["a", "", "b", "a", None, " c "]),
            ["a", "b", "c"],
        )

    def test_pool_hits_any_token(self) -> None:
        mw = auth.BearerAuthMiddleware(_inner,
                                       tokens=["key-1", "key-2", "key-3"])
        self.assertTrue(mw.enabled)
        self.assertEqual(mw.count, 3)
        for token in ("key-1", "key-2", "key-3"):
            self.assertEqual(asyncio.run(_status(mw, token)), 200)
        self.assertEqual(asyncio.run(_status(mw, "revoked")), 401)
        self.assertEqual(asyncio.run(_status(mw, None)), 401)

    def test_empty_pool_passthrough(self) -> None:
        mw = auth.BearerAuthMiddleware(_inner, tokens=[])
        self.assertFalse(mw.enabled)
        self.assertEqual(asyncio.run(_status(mw, None)), 200)

    def test_lifespan_passthrough(self) -> None:
        mw = auth.BearerAuthMiddleware(_inner, tokens=["k"])
        called = []

        async def inner(scope, receive, send):
            called.append(1)

        mw.app = inner
        asyncio.run(mw({"type": "lifespan"}, None, None))
        self.assertEqual(len(called), 1)

    def test_is_loopback_host(self) -> None:
        for host in ("127.0.0.1", "127.1.2.3", "localhost", "::1"):
            self.assertTrue(auth.is_loopback_host(host), host)
        for host in ("0.0.0.0", "::", "192.168.1.10", "", "example.com"):
            self.assertFalse(auth.is_loopback_host(host), host)


if __name__ == "__main__":
    unittest.main()
