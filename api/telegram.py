"""
Vercel kirish nuqtasi: /api/telegram

POST — Telegram webhook'i. GET/HEAD — ping (UptimeRobot) va soatlik jadval (vercel.json).
"""

import asyncio
import json
import traceback
from http.server import BaseHTTPRequestHandler

from bot import serverless


class handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: dict) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _not_configured(self) -> bool:
        missing = serverless.missing_env()
        if missing:
            self._reply(503, {"ok": False, "env_yoq": missing})
        return bool(missing)

    def do_POST(self):
        if self._not_configured():
            return
        if not serverless.secret_ok(self.headers.get("X-Telegram-Bot-Api-Secret-Token")):
            self._reply(401, {"ok": False})
            return
        try:
            update = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            asyncio.run(serverless.handle_update(update))
        except Exception:
            # 200 qaytaramiz: aks holda Telegram xuddi shu xabarni qayta-qayta yuboraveradi
            traceback.print_exc()
        self._reply(200, {"ok": True})

    def do_GET(self):
        if self._not_configured():
            return
        try:
            self._reply(200, asyncio.run(serverless.run_checks()))
        except Exception:
            traceback.print_exc()
            self._reply(500, {"ok": False})

    do_HEAD = do_GET
