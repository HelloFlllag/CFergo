# -*- coding: utf-8 -*-
"""更新检查器的纯逻辑与配置解析测试（不访问网络）。"""

from __future__ import annotations

from app import updater


class _FakeStore:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def get(self, key, default=None):
        if key == updater.MANIFEST_CONFIG_KEY:
            return self.value
        return default


def test_parse_version_variants():
    assert updater.parse_version("1.2.3") == (1, 2, 3)
    assert updater.parse_version("v1.2") == (1, 2, 0)
    assert updater.parse_version("1.0.1-beta") == (1, 0, 1)
    assert updater.parse_version("not-a-version") == (0, 0, 0)


def test_is_newer():
    assert updater.is_newer("1.0.2", "1.0.1") is True
    assert updater.is_newer("1.0.1", "1.0.1") is False
    assert updater.is_newer("1.0.0", "1.0.1") is False


def test_manifest_url_precedence(monkeypatch):
    monkeypatch.delenv(updater.MANIFEST_ENV, raising=False)
    assert updater.manifest_url_from_store(_FakeStore("https://store/v.json")) \
        == "https://store/v.json"
    monkeypatch.setattr(updater, "DEFAULT_MANIFEST_URL", "")
    assert updater.manifest_url_from_store(_FakeStore("")) == ""

    monkeypatch.setenv(updater.MANIFEST_ENV, "https://env/v.json")
    assert updater.manifest_url_from_store(_FakeStore("")) == "https://env/v.json"
    assert updater.manifest_url_from_store(_FakeStore("https://store/v.json")) \
        == "https://store/v.json"


def test_default_manifest_points_to_cfergo_repo():
    assert updater.DEFAULT_MANIFEST_URL == (
        "https://raw.githubusercontent.com/HelloFlllag/CFergo/main/version.json"
    )


def test_check_without_manifest_returns_error(monkeypatch):
    monkeypatch.delenv(updater.MANIFEST_ENV, raising=False)
    info = updater.check("1.0.1", "")
    assert info.ok is False
    assert "未配置更新源" in info.error


def test_check_invalid_url_is_reported_not_raised():
    info = updater.check("1.0.1", "not-a-valid-url", timeout=0.01)
    assert info.ok is False
    assert "检查更新失败" in info.error


def test_evaluate_no_update():
    info = updater.evaluate({"latest": "1.0.1"}, "1.0.1")
    assert info.ok is True
    assert info.has_update is False


def test_evaluate_full_update():
    raw = {
        "latest": "1.0.2",
        "notes": "修复若干问题",
        "assets": {
            "full": {
                "url": "https://example.com/CFergo-1.0.2.zip",
                "sha256": "abc",
                "size": 10,
            }
        },
    }
    info = updater.evaluate(raw, "1.0.1")
    assert info.has_update is True
    assert info.needs_full is True
    assert info.download_url.endswith("CFergo-1.0.2.zip")
    assert info.notes == "修复若干问题"


def test_evaluate_prefers_matching_patch():
    raw = {
        "latest": "1.0.2",
        "assets": {
            "patch": {"from": "1.0.1", "url": "https://x/patch.zip"},
            "full": {"url": "https://x/full.zip"},
        },
    }
    info = updater.evaluate(raw, "1.0.1")
    assert info.needs_full is False
    assert info.download_url.endswith("patch.zip")


def test_evaluate_below_min_supported_forces_full():
    raw = {
        "latest": "1.0.2",
        "min_supported": "1.0.1",
        "assets": {"patch": {"from": "1.0.0", "url": "https://x/patch.zip"}},
    }
    info = updater.evaluate(raw, "1.0.0")
    assert info.has_update is True
    assert info.needs_full is True


def test_evaluate_missing_latest_and_missing_asset():
    assert updater.evaluate({}, "1.0.1").error
    raw = {"latest": "1.0.2", "assets": {}}
    info = updater.evaluate(raw, "1.0.1")
    assert info.has_update is True
    assert "未提供可用的下载地址" in info.error
