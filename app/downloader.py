"""异步流式下载引擎：断点续传、进度事件、取消机制。"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import httpx

from . import storage

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
PROGRESS_INTERVAL = 0.15  # 与 Rust 版本 150ms 一致


class DownloadManager:
    def __init__(self, emit: Callable[[str, dict[str, Any]], None]) -> None:
        self._emit = emit
        self._cancel_flags: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            flag = self._cancel_flags.get(task_id)
        return bool(flag and flag.is_set())

    def cancel(self, task_id: str) -> None:
        with self._lock:
            flag = self._cancel_flags.get(task_id)
            if flag:
                flag.set()
        if flag is None:
            return
        records = storage.update_history_status(task_id, "cancelled")
        for record in records:
            if record.get("id") == task_id:
                self._emit("download://progress", {
                    "task_id": task_id,
                    "downloaded_bytes": record.get("downloaded_bytes", 0),
                    "total_bytes": record.get("total_bytes", 0),
                    "progress": record.get("progress", 0),
                    "speed": 0,
                    "status": "cancelled",
                })
                break

    def start(self, params: dict[str, Any]) -> dict[str, Any]:
        task_id = f"task_{uuid.uuid4()}"
        flag = threading.Event()
        with self._lock:
            self._cancel_flags[task_id] = flag

        save_path = params.get("custom_save_path") or storage.generate_save_path(
            params.get("title") or "video",
            params.get("author"),
            params.get("quality"),
            params.get("media_type") or "video",
        )
        url = params.get("url") or ""

        record: dict[str, Any] = {
            "id": task_id,
            "title": params.get("title") or "video",
            "platform": params.get("platform") or "other",
            "media_type": params.get("media_type") or "video",
            "quality": params.get("quality"),
            "download_url": url,
            "save_path": save_path,
            "total_bytes": 0,
            "downloaded_bytes": 0,
            "progress": 0,
            "status": "downloading",
            "created_at": int(datetime.now().timestamp()),
            "completed_at": None,
        }
        storage.append_or_update_history(record)

        thread = threading.Thread(
            target=self._run, args=(task_id, record, flag, url, save_path),
            daemon=True, name=f"download-{task_id}")
        with self._lock:
            self._threads[task_id] = thread
        thread.start()
        return record

    def _run(self, task_id: str, record: dict[str, Any], flag: threading.Event,
             url: str, save_path: str) -> None:
        part_path = Path(f"{save_path}.part")
        part_path.parent.mkdir(parents=True, exist_ok=True)
        downloaded = part_path.stat().st_size if part_path.exists() else 0
        headers = {"User-Agent": UA}
        if downloaded > 0:
            headers["Range"] = f"bytes={downloaded}-"

        last_emit = 0.0
        last_bytes = downloaded
        try:
            with httpx.Client(timeout=60.0, follow_redirects=True, http2=False) as client:
                with client.stream("GET", url, headers=headers) as response:
                    if response.status_code not in (200, 206):
                        raise RuntimeError(f"Download failed with status: {response.status_code}")
                    # 服务端不支持 Range 时从头开始
                    if response.status_code == 200 and downloaded > 0:
                        downloaded = 0

                    total = downloaded + (int(response.headers.get("content-length") or 0))
                    record["total_bytes"] = total
                    mode = "ab" if response.status_code == 206 and downloaded > 0 else "wb"

                    with part_path.open(mode) as fh:
                        for chunk in response.iter_bytes(chunk_size=64 * 1024):
                            if flag.is_set():
                                return
                            fh.write(chunk)
                            downloaded += len(chunk)

                            now = time.monotonic()
                            if now - last_emit >= PROGRESS_INTERVAL:
                                speed = (downloaded - last_bytes) / (now - last_emit)
                                self._emit_progress(task_id, downloaded, total, speed)
                                last_emit = now
                                last_bytes = downloaded

            if flag.is_set():
                return

            target = Path(save_path)
            if target.exists():
                target.unlink()
            os.replace(part_path, target)
            record["downloaded_bytes"] = downloaded
            record["progress"] = 100.0
            storage.update_history_status(task_id, "completed",
                                          downloaded_bytes=downloaded,
                                          total_bytes=total,
                                          progress=100.0,
                                          save_path=save_path)
            self._emit("download://completed", {
                "task_id": task_id, "save_path": save_path})
            self._emit_progress(task_id, downloaded, total, 0, status="completed")
        except Exception as exc:  # noqa: BLE001
            if flag.is_set():
                return
            storage.update_history_status(task_id, "failed", error_message=str(exc))
            self._emit("download://failed", {"task_id": task_id, "error": str(exc)})

    def _emit_progress(self, task_id: str, downloaded: int, total: int,
                       speed: float, status: str = "downloading") -> None:
        self._emit("download://progress", {
            "task_id": task_id,
            "downloaded_bytes": downloaded,
            "total_bytes": total,
            "progress": round(downloaded / total * 100, 2) if total else 0,
            "speed": round(speed, 2),
            "status": status,
        })
