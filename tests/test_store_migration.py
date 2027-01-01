# -*- coding: utf-8 -*-
"""CFergo 更名后的旧配置迁移测试。"""

from __future__ import annotations

import json

from app import store


def test_legacy_config_copied_on_first_run(tmp_path, monkeypatch):
    new_dir = tmp_path / "CFergo"
    legacy = tmp_path / "old" / "config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"theme_mode": "dark"}), encoding="utf-8")

    monkeypatch.setattr(store, "_config_dir", lambda: new_dir)
    monkeypatch.setattr(store, "_legacy_config_file", lambda: legacy)

    settings = store.SettingsStore()
    assert settings.path == new_dir / "config.json"
    assert settings.path.is_file()
    assert settings.get("theme_mode") == "dark"


def test_existing_new_config_not_overwritten(tmp_path, monkeypatch):
    new_dir = tmp_path / "CFergo"
    new_dir.mkdir(parents=True)
    current = new_dir / "config.json"
    current.write_text(json.dumps({"theme_mode": "light"}), encoding="utf-8")
    legacy = tmp_path / "old" / "config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps({"theme_mode": "dark"}), encoding="utf-8")

    monkeypatch.setattr(store, "_config_dir", lambda: new_dir)
    monkeypatch.setattr(store, "_legacy_config_file", lambda: legacy)

    settings = store.SettingsStore()
    assert settings.get("theme_mode") == "light"
