"""本地 HTTP 服务：托管前端 dist 静态资源，并提供媒体代理。

媒体代理承担两项职责：
  1. 绕开防盗链（按平台注入正确 Referer）
  2. 支持 Range 请求，使 <video> 可拖拽快进
统一在 127.0.0.1 随机端口上以单服务提供，前端因此处于安全上下文，
navigator.clipboard 可正常工作。
"""

from __future__ import annotations

import http.server
import socketserver
import threading
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

REFERERS = {
    "douyin": "https://www.douyin.com/",
    "tiktok": "https://www.tiktok.com/",
    "rednote": "https://www.xiaohongshu.com/",
    "kuaishou": "https://www.kuaishou.com/",
    "bilibili": "https://www.bilibili.com/",
}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class LocalServer:
    def __init__(self, dist_dir: Path) -> None:
        self.dist_dir = dist_dir.resolve()
        self.port = 0
        self._httpd: socketserver.ThreadingTCPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> int:
        dist = self.dist_dir
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                pass  # 静默访问日志

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self._cors()
                self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
                self.end_headers()

            def do_HEAD(self) -> None:  # noqa: N802
                self._dispatch(head_only=True)

            def do_GET(self) -> None:  # noqa: N802
                self._dispatch(head_only=False)

            def _cors(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")

            def _dispatch(self, head_only: bool) -> None:
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/__proxy":
                    server._proxy(self, dict(urllib.parse.parse_qs(parsed.query)), head_only)
                else:
                    server._static(self, parsed.path, head_only)

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = Server(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True, name="local-http-server")
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _static(self, handler: http.server.BaseHTTPRequestHandler,
                path: str, head_only: bool) -> None:
        rel = urllib.parse.unquote(path).lstrip("/")
        if not rel or rel.endswith("/"):
            rel += "index.html"
        target = (self.dist_dir / rel).resolve()
        try:
            target.relative_to(self.dist_dir.resolve())
        except ValueError:
            handler.send_error(403)
            return
        if not target.is_file():
            # SPA 回退到 index.html
            target = self.dist_dir / "index.html"
        if not target.is_file():
            handler.send_error(404)
            return

        data = target.read_bytes()
        handler.send_response(200)
        handler.send_header("Content-Type", MIME.get(target.suffix, "application/octet-stream"))
        handler.send_header("Content-Length", str(len(data)))
        handler._cors()
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        if not head_only:
            handler.wfile.write(data)

    def _proxy(self, handler: http.server.BaseHTTPRequestHandler,
               query: dict[str, list[str]], head_only: bool) -> None:
        url_values = query.get("url") or []
        if not url_values:
            handler.send_error(400, "missing url")
            return
        url = url_values[0]
        platform = (query.get("platform") or ["douyin"])[0]
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            handler.send_error(400, "invalid url")
            return
        headers = {"User-Agent": UA, "Referer": REFERERS.get(platform, REFERERS["douyin"])}
        range_header = handler.headers.get("Range")
        if range_header:
            headers["Range"] = range_header

        try:
            with httpx.Client(timeout=30.0, http2=False, follow_redirects=True) as client:
                if head_only:
                    upstream = client.head(url, headers=headers)
                    handler.send_response(upstream.status_code)
                    has_length = bool(upstream.headers.get("content-length"))
                    for key in ("content-type", "content-length", "content-range",
                                "accept-ranges", "content-encoding"):
                        value = upstream.headers.get(key)
                        if value:
                            handler.send_header(key, value)
                    handler._cors()
                    if not has_length:
                        handler.send_header("Connection", "close")
                        handler.close_connection = True
                    handler.end_headers()
                    return

                with client.stream("GET", url, headers=headers) as upstream:
                    handler.send_response(upstream.status_code)
                    has_length = bool(upstream.headers.get("content-length"))
                    for key in ("content-type", "content-length", "content-range",
                                "accept-ranges", "content-encoding"):
                        value = upstream.headers.get(key)
                        if value:
                            handler.send_header(key, value)
                    handler._cors()
                    handler.send_header("Cache-Control", "no-store")
                    if not has_length:
                        handler.send_header("Connection", "close")
                        handler.close_connection = True
                    handler.end_headers()
                    for chunk in upstream.iter_raw(chunk_size=64 * 1024):
                        handler.wfile.write(chunk)
        except Exception as exc:  # noqa: BLE001
            try:
                handler.send_error(502, str(exc)[:200])
            except Exception:  # noqa: BLE001 - 客户端可能已断开
                pass
