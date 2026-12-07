"""设置与下载历史的 JSON 持久化、路径生成与文件名清洗。

数据位置与 Rust 版本保持一致：%LOCALAPPDATA%/FreeVideoDownloader/
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

APP_DIR_NAME = "FreeVideoDownloader"

DEFAULT_SETTINGS: dict[str, Any] = {
    "default_download_dir": str(Path.home() / "Downloads" / "FreeVideoDownloader"),
    "auto_organize_by_author": False,
    "auto_organize_by_date": False,
    "naming_template": "{title}_{quality}",
    "auto_monitor_clipboard": True,
    "max_concurrent_downloads": 3,
    "theme": "system",
    "close_to_tray": False,
}

_INVALID_FILENAME = re.compile(r'[\\/:*?"<>|\r\n\t]')
_HISTORY_LOCK = threading.Lock()


def app_data_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif os.name == "posix" and sys_is_macos():
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    path = Path(base) / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def sys_is_macos() -> bool:
    import sys
    return sys.platform == "darwin"


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def history_path() -> Path:
    return app_data_dir() / "history.json"


def load_settings() -> dict[str, Any]:
    path = settings_path()
    if not path.exists():
        save_settings(DEFAULT_SETTINGS)
        return dict(DEFAULT_SETTINGS)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("settings.json is not an object")
    except Exception:  # noqa: BLE001 - 损坏时回写默认值，与原实现一致
        save_settings(DEFAULT_SETTINGS)
        return dict(DEFAULT_SETTINGS)
    merged = dict(DEFAULT_SETTINGS)
    merged.update(loaded)
    return merged


def save_settings(settings: dict[str, Any]) -> None:
    _write_json(settings_path(), settings)


def load_history() -> list[dict[str, Any]]:
    path = history_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def save_history(records: list[dict[str, Any]]) -> None:
    _write_json(history_path(), records)


def append_or_update_history(record: dict[str, Any]) -> list[dict[str, Any]]:
    with _HISTORY_LOCK:
        records = load_history()
        records = [r for r in records if r.get("id") != record.get("id")]
        records.insert(0, record)
        save_history(records)
        return records


def update_history_status(task_id: str, status: str, **extra: Any) -> list[dict[str, Any]]:
    with _HISTORY_LOCK:
        records = load_history()
        for record in records:
            if record.get("id") == task_id:
                record["status"] = status
                record.update(extra)
                if status in ("completed", "failed", "cancelled"):
                    record["completed_at"] = int(datetime.now().timestamp())
        save_history(records)
        return records


def clear_history() -> None:
    with _HISTORY_LOCK:
        save_history([])


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def sanitize_filename(name: str) -> str:
    cleaned = _INVALID_FILENAME.sub("_", name).strip()
    cleaned = cleaned[:64]
    return cleaned or "media"


def extension_for(media_type: str) -> str:
    return {"image": "jpg", "audio": "mp3"}.get(media_type, "mp4")


def generate_save_path(title: str, author: str | None, quality: str | None,
                       media_type: str, settings: dict[str, Any] | None = None) -> str:
    settings = settings or load_settings()
    root = Path(settings.get("default_download_dir") or DEFAULT_SETTINGS["default_download_dir"])
    parts: list[str] = []
    if settings.get("auto_organize_by_author") and author:
        parts.append(sanitize_filename(author))
    if settings.get("auto_organize_by_date"):
        parts.append(datetime.now().strftime("%Y-%m-%d"))

    template = settings.get("naming_template") or "{title}"
    filename = template.replace("{title}", sanitize_filename(title))
    filename = filename.replace("{author}", sanitize_filename(author or "unknown"))
    filename = filename.replace("{quality}", sanitize_filename(quality or "default"))
    filename = sanitize_filename(filename)
    if quality and quality not in filename:
        filename = f"{filename}_{sanitize_filename(quality)}"

    target = root.joinpath(*parts, f"{filename}.{extension_for(media_type)}")
    target.parent.mkdir(parents=True, exist_ok=True)
    return str(target)
