# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from qfluentwidgets import Theme, setTheme

from app import theme as theme_module
from app.main_window import MainWindow
from app.store import SettingsStore


def _icon_path() -> Path | None:
    from lib.runtime_paths import find_resource
    return find_resource("static/favicon.ico", "static/favicon_256.ico",
                         "static/favicon_128.ico")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("28zenro")
    app.setOrganizationName("28zenro")


    icon_file = _icon_path()
    if icon_file is not None and icon_file.is_file():
        app.setWindowIcon(QIcon(str(icon_file)))

    store = SettingsStore()
    mode = store.get("theme_mode", default="light")
    setTheme(Theme.DARK if mode == theme_module.THEME_DARK else Theme.LIGHT)
    theme_module.apply_theme(app, mode)

    from lib import proxy_pool  # noqa: E402
    proxy_pool.load_config(store.get("proxy_pool", default={}))

    def _save_proxy_cache(keys) -> None:
        store.set(list(keys), "proxy_pool", "cache")
        store.save()
    proxy_pool.set_cache_saver(_save_proxy_cache)

    window = MainWindow(theme_module.palette_from_store(store, mode), store)

    def _stop_mcp_on_quit() -> None:
        try:
            from lib import mcp_server_control as msc
            msc.current_manager().stop()
        except Exception:  # noqa: BLE001  退出路径不抛异常
            pass
    app.aboutToQuit.connect(_stop_mcp_on_quit)

    from app.splash import SplashScreen  # noqa: E402
    palette = theme_module.palette_from_store(store, mode)
    splash = SplashScreen(palette)
    splash.show_centered()

    def _finish() -> None:
        splash.fade_out_and_close(window.show)

    QTimer.singleShot(900, _finish)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
