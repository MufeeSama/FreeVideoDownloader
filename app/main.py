"""Free Video Downloader - pywebview 版应用入口。"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Callable

import pystray
import webview
from PIL import Image
from pystray import MenuItem as Item

from .api import JsApi
from .server import LocalServer


def resource_path(relative: str) -> Path:
    """兼容 PyInstaller onefile 的资源定位。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent / relative


def dist_dir() -> Path:
    bundled = resource_path("dist")
    if (bundled / "index.html").is_file():
        return bundled
    return Path(__file__).resolve().parent.parent / "dist"


def build_tray(window: webview.Window, show_callback: Callable[[], None],
               quit_callback: Callable[[], None]) -> pystray.Icon:
    icon_path = resource_path("assets/icon.png")

    def on_show(_icon: pystray.Icon, _item: object) -> None:
        show_callback()

    def on_quit(_icon: pystray.Icon, _item: object) -> None:
        quit_callback()

    image = Image.open(icon_path) if icon_path.is_file() else Image.new("RGB", (64, 64), "#1f2937")
    return pystray.Icon(
        "FreeVideoDownloader",
        image,
        "Free Video Downloader",
        menu=pystray.Menu(
            Item("显示窗口", on_show, default=True),
            Item("退出", on_quit),
        ),
    )


def main() -> None:
    webview.settings["DRAG_REGION_SELECTOR"] = "[data-webview-drag-region]"
    webview.settings["DRAG_REGION_DIRECT_TARGET_ONLY"] = True
    debug_port = os.environ.get("FVD_DEBUG_PORT", "").strip()
    if debug_port:
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(debug_port)

    server = LocalServer(dist_dir())
    server.start()

    api = JsApi(lambda: server)
    dev_url = os.environ.get("FVD_DEV_URL", "").strip()
    target_url = dev_url or f"{server.base_url}/"

    window = webview.create_window(
        "Free Video Downloader",
        target_url,
        js_api=api,
        width=980,
        height=720,
        min_size=(820, 600),
        frameless=True,
        easy_drag=False,
        shadow=True,
    )
    api._bind(window)

    exit_state = {"requested": False}

    def quit_app() -> None:
        if exit_state["requested"]:
            return
        exit_state["requested"] = True
        window.destroy()

    api._set_quit(quit_app)

    def notify_close_request() -> None:
        try:
            window.evaluate_js(
                "window.dispatchEvent(new CustomEvent('app://close-request'))")
        except Exception:  # noqa: BLE001 - 窗口可能正在关闭
            pass

    def on_closing() -> bool:
        """未确认退出时阻止关闭并通知前端；已确认时放行。"""
        if exit_state["requested"]:
            return True
        threading.Thread(target=notify_close_request, daemon=True,
                         name="close-request").start()
        return False

    window.events.closing += on_closing

    tray = build_tray(window, api.window_show, quit_app)
    threading.Thread(target=tray.run, daemon=True, name="tray").start()

    try:
        webview.start()
    finally:
        try:
            tray.stop()
        except Exception:  # noqa: BLE001 - 托盘可能已停止
            pass
        server.stop()


if __name__ == "__main__":
    main()
