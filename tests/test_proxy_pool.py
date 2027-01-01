# -*- coding: utf-8 -*-
"""全局代理池的解析与配置开关测试（不访问网络）。"""

from __future__ import annotations

import pytest

from lib import proxy_pool as pp


@pytest.fixture(autouse=True)
def _reset_config():
    saved = pp.config()
    try:
        yield
    finally:
        pp.load_config(saved)


@pytest.mark.parametrize(
    "line,host,port,proto",
    [
        ("127.0.0.1:8080", "127.0.0.1", 8080, "http"),
        ("http://1.2.3.4:3128", "1.2.3.4", 3128, "http"),
        ("socks5://5.6.7.8:1080", "5.6.7.8", 1080, "socks5"),
        ("socks4://9.9.9.9:1081", "9.9.9.9", 1081, "socks4"),
        ("  10.0.0.1:8888  # comment", "10.0.0.1", 8888, "http"),
    ],
)
def test_parse_proxy_valid(line, host, port, proto):
    entry = pp.parse_proxy(line)
    assert entry is not None
    assert entry.host == host
    assert entry.port == port
    assert entry.protocol == proto


@pytest.mark.parametrize("line", ["", "   ", "# comment", "no-port", "1.2.3.4:0",
                                  "1.2.3.4:70000", "1.2.3.4:abc"])
def test_parse_proxy_invalid(line):
    assert pp.parse_proxy(line) is None


def test_proxy_entry_helpers():
    entry = pp.parse_proxy("http://127.0.0.1:8080")
    assert entry is not None
    assert entry.address == "127.0.0.1:8080"
    assert entry.key == "http://127.0.0.1:8080"
    assert entry.requests_proxies() == {
        "http": "http://127.0.0.1:8080",
        "https": "http://127.0.0.1:8080",
    }
    data = entry.to_dict()
    assert data["proxy"] == "127.0.0.1:8080"
    assert data["protocol"] == "http"


def test_load_config_normalizes_bad_protocol():
    pp.load_config({"protocol": "ftp", "enabled": True})
    cfg = pp.config()
    assert cfg["protocol"] in ("http", "socks4", "socks5")
    assert pp.is_enabled() is True


def test_tool_proxy_override():
    pp.load_config({"tool_proxy": {"web_fuzz": False, "keep": True}})
    assert pp.should_use_proxy("web_fuzz") is False
    assert pp.should_use_proxy("other_tool") is True
    assert pp.should_use_proxy(None) is True

    pp.set_tool_proxy("web_fuzz", True)
    assert pp.should_use_proxy("web_fuzz") is True
    pp.set_tool_proxy("jsfinder", False)
    assert pp.should_use_proxy("jsfinder") is False
    assert pp.tool_proxy_overrides() == {"jsfinder": False}
