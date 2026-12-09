#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地预览构建后的前端：静态服务 frontend/dist，并把 /api/* 反代到后端。

等价于 docker-compose 里 nginx（8020）+ backend（13020）的路径关系，
便于在没有 Docker/浏览器自动化时做 HTTP 级端到端冒烟：

    python verify/serve_frontend.py --port 8021
    curl http://127.0.0.1:8021/                # dist/index.html
    curl http://127.0.0.1:8021/api/health       # 经反代到 uvicorn
    curl 'http://127.0.0.1:8021/api/round/latest'
"""
from __future__ import annotations

import argparse
import http.server
import urllib.error
import urllib.request
from pathlib import Path

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


class Handler(http.server.BaseHTTPRequestHandler):
    dist: Path = Path("/workspace/frontend/dist")
    api_base: str = "http://127.0.0.1:13020"

    def log_message(self, fmt, *args):  # 安静一点
        pass

    def _proxy_api(self) -> None:
        url = self.api_base + self.path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        req = urllib.request.Request(url, data=body, method=self.command)
        for h in ("Content-Type", "Accept"):
            if self.headers.get(h):
                req.add_header(h, self.headers[h])
        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                data = resp.read()
                self.send_response(resp.status)
                ctype = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:  # noqa: BLE001
            msg = f'{{"detail":"proxy error: {e}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

    def _serve_static(self) -> None:
        path = self.path.split("?", 1)[0]
        rel = path.lstrip("/")
        target = (self.dist / rel).resolve()
        try:
            target.relative_to(self.dist.resolve())
        except ValueError:
            self.send_error(403)
            return
        if target.is_dir() or not target.is_file():
            # SPA 回退：前端只有一个入口
            target = self.dist / "index.html"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            self._proxy_api()
        else:
            self._serve_static()

    def do_POST(self):
        if self.path.startswith("/api/"):
            self._proxy_api()
        else:
            self.send_error(405)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", default="/workspace/frontend/dist")
    ap.add_argument("--api", default="http://127.0.0.1:13020")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8021)
    args = ap.parse_args()
    Handler.dist = Path(args.dist)
    Handler.api_base = args.api.rstrip("/")
    if not (Handler.dist / "index.html").exists():
        raise SystemExit(f"dist 不存在：{Handler.dist}（先在 frontend/ 执行 npm run build）")
    srv = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"frontend preview: http://{args.host}:{args.port}  dist={Handler.dist}  api={Handler.api_base}",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
