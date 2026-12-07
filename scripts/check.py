"""Offline checks for the Python backend and local server."""

from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import storage
from app.api import JsApi
from app.parser import (
    CUSTOM_MAP_FROM,
    CUSTOM_MAP_TO,
    HELLOTIK_FIXED_KEY,
    _custom_substitute,
    _reverse_chunks,
    _xor90,
    decrypt_hellotik_payload,
)
from app.server import LocalServer

_INVERSE_SUB_TABLE = {ord(to): ord(frm) for frm, to in zip(CUSTOM_MAP_FROM, CUSTOM_MAP_TO)}


def _inverse_substitute(text: str) -> str:
    return text.translate(_INVERSE_SUB_TABLE)


def _encrypt_envelope(payload: dict, key: bytes) -> tuple[str, str]:
    iv = os.urandom(16)
    plain = json.dumps(payload).encode("utf-8")
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    cipher = encryptor.update(padded) + encryptor.finalize()

    c4 = base64.b64encode(cipher).decode("ascii")
    i4 = base64.b64encode(iv).decode("ascii")
    data = base64.b64encode(
        _xor90(_reverse_chunks(_inverse_substitute(c4))).encode("latin-1")
    ).decode("ascii")
    enc_key = base64.b64encode(
        _xor90(_reverse_chunks(_inverse_substitute(i4))).encode("latin-1")
    ).decode("ascii")
    return data, enc_key


def check_crypto() -> None:
    payload = {"title": "测试视频", "videos": [{"url": "https://example.com/a.mp4"}]}
    data, key = _encrypt_envelope(payload, HELLOTIK_FIXED_KEY)
    assert decrypt_hellotik_payload(data, key) == payload
    assert _custom_substitute("ZYX") == "ABC"
    assert _reverse_chunks("123456789") == "876543219"
    print("ok crypto")


def check_storage() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="fvd-check-"))
    old_local_app_data = os.environ.get("LOCALAPPDATA")
    os.environ["LOCALAPPDATA"] = str(tmp)
    try:
        settings = storage.load_settings()
        assert settings["naming_template"] == "{title}_{quality}"
        settings["default_download_dir"] = str(tmp / "downloads")
        settings["auto_organize_by_author"] = True
        settings["auto_organize_by_date"] = True
        storage.save_settings(settings)

        save_path = Path(storage.generate_save_path(
            "测试:视频/标题", "作者", "1080p", "video", settings))
        assert save_path.suffix == ".mp4"
        assert "1080p" in save_path.name
        assert "作者" in str(save_path)

        storage.append_or_update_history({"id": "t1", "title": "x", "status": "downloading"})
        storage.update_history_status("t1", "completed", downloaded_bytes=10)
        records = storage.load_history()
        assert records[0]["status"] == "completed"
        assert records[0]["downloaded_bytes"] == 10
        storage.clear_history()
        assert storage.load_history() == []
    finally:
        if old_local_app_data is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = old_local_app_data
        shutil.rmtree(tmp)
    print("ok storage")


def check_server() -> None:
    dist = Path("dist")
    if not (dist / "index.html").is_file():
        raise SystemExit("dist/index.html missing; run npm run build first")
    server = LocalServer(dist)
    server.start()
    try:
        response = httpx.get(f"{server.base_url}/", timeout=5.0)
        assert response.status_code == 200
        assert 'id="root"' in response.text
        bad = httpx.get(f"{server.base_url}/__proxy?url=file:///etc/passwd", timeout=5.0)
        assert bad.status_code == 400
    finally:
        server.stop()
    print("ok server")


def check_api_surface() -> None:
    api = JsApi(lambda: None)
    for name in (
        "parse_video",
        "start_download",
        "cancel_download",
        "get_download_history",
        "get_app_settings",
        "save_app_settings",
        "select_directory",
        "clipboard_read",
        "window_toggle_maximize",
        "window_confirm_exit",
    ):
        assert callable(getattr(api, name))
    print("ok api")


def main() -> None:
    check_crypto()
    check_storage()
    check_api_surface()
    check_server()
    print("all checks passed")


if __name__ == "__main__":
    main()
