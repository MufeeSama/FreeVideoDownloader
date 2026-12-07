"""暴露给前端的 pywebview js_api 桥接层。

前端调用方式：window.pywebview.api.<method>(...args)
事件推送：Python 调用 window.evaluate_js 触发 CustomEvent，前端在 desktopApi 层监听。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import pyperclip
import webview

from . import storage
from .downloader import DownloadManager
from .parser import parse_video_url


class JsApi:
    def __init__(self, get_server: Callable[[], Any]) -> None:
        self._window: webview.Window | None = None
        self._get_server = get_server
        self._quit: Callable[[], None] | None = None
        self._maximized = False
        self._minimized = False
        self._maximized_before_minimize = False
        self._downloads = DownloadManager(self._emit)

    def _bind(self, window: webview.Window) -> None:
        self._window = window
        window.events.maximized += self._on_maximized
        window.events.restored += self._on_restored
        window.events.minimized += self._on_minimized

    def _set_quit(self, quit_callback: Callable[[], None]) -> None:
        self._quit = quit_callback

    # ---------- 事件推送 ----------
    def _emit(self, event_name: str, payload: dict[str, Any]) -> None:
        if self._window is None:
            return
        script = (
            "window.dispatchEvent(new CustomEvent("
            + json.dumps(event_name)
            + ", { detail: "
            + json.dumps(payload, ensure_ascii=False)
            + " }))"
        )
        try:
            self._window.evaluate_js(script)
        except Exception:  # noqa: BLE001 - 窗口可能正在关闭
            pass

    def _on_maximized(self) -> None:
        self._maximized = True
        self._minimized = False
        self._emit("window://maximized", {"maximized": True})

    def _on_restored(self) -> None:
        self._maximized = False
        self._minimized = False
        self._emit("window://maximized", {"maximized": False})

    def _on_minimized(self) -> None:
        self._maximized_before_minimize = self._maximized
        self._maximized = False
        self._minimized = True
        self._emit("window://maximized", {"maximized": False})

    # ---------- 解析 ----------
    def parse_video(self, raw_input: str) -> dict[str, Any]:
        result, _warning = parse_video_url(raw_input)
        return result

    # ---------- 代理 ----------
    def get_video_proxy_url(self, url: str, platform: str = "douyin") -> str:
        server = self._get_server()
        if not server or not getattr(server, "port", 0):
            return url
        query = urllib.parse.urlencode({"url": url, "platform": platform})
        return f"{server.base_url}/__proxy?{query}"

    # ---------- 下载 ----------
    def start_download(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._downloads.start(params)

    def cancel_download(self, task_id: str) -> None:
        self._downloads.cancel(task_id)

    def get_download_history(self) -> list[dict[str, Any]]:
        return storage.load_history()

    def clear_download_history(self) -> None:
        storage.clear_history()

    # ---------- 设置 ----------
    def get_app_settings(self) -> dict[str, Any]:
        return storage.load_settings()

    def save_app_settings(self, settings: dict[str, Any]) -> None:
        storage.save_settings(settings)

    # ---------- 文件与系统 ----------
    def open_in_explorer(self, file_path: str) -> None:
        if not os.path.exists(file_path):
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{file_path}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", file_path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(file_path)])

    def open_folder(self, folder_path: str) -> None:
        path = Path(folder_path)
        if path.is_file():
            path = path.parent
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        target = str(path)
        if sys.platform == "win32":
            os.startfile(target)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])

    def get_suggested_save_path(self, title: str, author: str | None = None,
                                quality: str | None = None,
                                media_type: str = "video") -> str:
        return storage.generate_save_path(title, author, quality, media_type)

    def select_directory(self, default_path: str | None = None) -> str | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.FOLDER,
            directory=default_path or "",
            allow_multiple=False,
        )
        if isinstance(result, (list, tuple)) and result:
            return str(result[0])
        if isinstance(result, str):
            return result
        return None

    # ---------- 剪贴板（走 Python 桥，避免浏览器权限问题） ----------
    def clipboard_read(self) -> str:
        try:
            return pyperclip.paste()
        except Exception:  # noqa: BLE001
            return ""

    def clipboard_write(self, text: str) -> None:
        try:
            pyperclip.copy(text)
        except Exception:  # noqa: BLE001
            pass

    # ---------- 窗口控制 ----------
    def window_minimize(self) -> None:
        if self._window is not None:
            self._window.minimize()

    def window_show(self) -> None:
        if self._window is None:
            return
        if self._minimized:
            self._window.restore()
            if self._maximized_before_minimize:
                self._window.maximize()
            self._minimized = False
        self._window.show()

    def window_toggle_maximize(self) -> None:
        if self._window is None:
            return
        if self._maximized:
            self._window.restore()
        else:
            self._window.maximize()

    def window_is_maximized(self) -> bool:
        return self._maximized

    def window_close(self) -> None:
        self._request_quit()

    def window_confirm_exit(self) -> None:
        self._request_quit()

    def _request_quit(self) -> None:
        if self._quit is not None:
            self._quit()
        elif self._window is not None:
            self._window.destroy()
