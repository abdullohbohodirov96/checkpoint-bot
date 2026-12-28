"""
Vercel varianti testi: haqiqiy HTTP so'rovlar, soxta Telegram serveri va soxta Supabase bilan.
Ishga tushirish: python -m tests.test_vercel
"""

import json
import os
import threading
from datetime import datetime, timezone
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs

from tests.test_fines import FakeSupabase  # muhit o'zgaruvchilarini ham sozlaydi

os.environ["BOT_TOKEN"] = "123456:TEST"
os.environ["VERCEL_ENV"] = "production"
os.environ["VERCEL_PROJECT_PRODUCTION_URL"] = "bot.example.test"

from bot.config import get_settings  # noqa: E402

get_settings.cache_clear()

from bot.database import db  # noqa: E402

sb = db._supabase = FakeSupabase()

from aiogram import Bot  # noqa: E402
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.client.session.aiohttp import AiohttpSession  # noqa: E402
from aiogram.client.telegram import TelegramAPIServer  # noqa: E402
from aiohttp import ClientConnectorError, ServerDisconnectedError  # noqa: E402

from api.telegram import handler  # noqa: E402
from bot import serverless  # noqa: E402

WORKER, ADMIN = 501, 111
calls = []  # (usul, parametrlar)
webhook = {"url": "https://eski.onrender.com/webhook", "has_custom_certificate": False, "pending_update_count": 0}


class FakeTelegram(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        params = {k: v[0] for k, v in parse_qs(body).items()}
        method = self.path.rsplit("/", 1)[1]
        calls.append((method, params))
        message = {"message_id": 1, "date": 0, "chat": {"id": int(params.get("chat_id", 0) or 0), "type": "private"}}
        if method == "setWebhook":
            webhook["url"] = params["url"]
        result = {"setWebhook": True, "answerCallbackQuery": True, "getWebhookInfo": webhook}.get(method, message)
        out = json.dumps({"ok": True, "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def serve(cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


handler.log_message = lambda *a: None
telegram, site = serve(FakeTelegram), serve(handler)
network_errors = []  # navbatdagi so'rovlarda chiqadigan tarmoq xatolari


class FlakySession(AiohttpSession):
    async def create_session(self):
        if network_errors:
            raise network_errors.pop(0)
        return await super().create_session()

    async def make_request(self, bot, method, timeout=None):
        try:
            return await super().make_request(bot, method, timeout)
        except (ClientConnectorError, ServerDisconnectedError) as e:
            raise serverless.TelegramNetworkError(method=method, message=str(e))


def make_test_bot():
    bot = Bot(
        token=serverless.config.BOT_TOKEN,
        session=FlakySession(api=TelegramAPIServer.from_base(telegram)),
        default=DefaultBotProperties(parse_mode="HTML"),
    )
    bot.session.middleware(serverless.RetryConnect())
    return bot


serverless.make_bot = make_test_bot


def request(method, data=None, secret=None):
    req = urllib.request.Request(site + "/api/telegram", method=method, data=data)
    if secret:
        req.add_header("X-Telegram-Bot-Api-Secret-Token", secret)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def update(uid, **content):
    """Telegram yuboradigan xabarni yuboradi va bot qilgan chaqiruvlarni qaytaradi."""
    user = {"id": uid, "is_bot": False, "first_name": "Ali", "username": "ali"}
    chat = {"id": uid, "type": "private"}
    if "callback" in content:
        body = {"callback_query": {"id": "1", "from": user, "chat_instance": "1", "data": content["callback"],
                                   "message": {"message_id": 1, "date": 0, "chat": chat, "text": "-"}}}
    else:
        body = {"message": {"message_id": 2, "date": 0, "chat": chat, "from": user, **content}}
    calls.clear()
    assert request("POST", json.dumps({"update_id": 1, **body}).encode(), serverless.webhook_secret())[0] == 200
    return list(calls)


def fsm_rows():
    return {r["key"]: r["value"] for r in sb.store.get("bot_settings", []) if r["key"].startswith("fsm:")}


def main():
    for t in ("checkpoints", "fines", "bot_settings", "bot_users"):
        sb.store.setdefault(t, [])
    sb.table("bot_settings").upsert({"key": "fines_launch_date", "value": "2026-11-20"}).execute()
    sb.table("objects").insert({"name": "Nurziyo 32", "latitude": 41.39, "longitude": 69.27, "radius": 500,
                                "start_date": None, "start_asked_at": None,
                                "fine_checked_until": None, "fine_warned_period": None}).execute()

    # Ping: webhook Render'dan Vercel'ga o'tadi; 25 daqiqa ichidagi keyingi ping yengil
    status, body = request("GET")
    assert status == 200 and json.loads(body)["webhook"]["joyida"], body
    hook = dict(calls)["setWebhook"]
    assert hook["url"] == "https://bot.example.test/api/telegram" and hook["secret_token"] == serverless.webhook_secret()
    assert set(json.loads(hook["allowed_updates"])) == {"message", "callback_query"}
    calls.clear()
    assert request("GET") == (200, b'{"ok": true}') and request("HEAD") == (200, b"") and not calls

    # Begona so'rov ishlanmaydi
    assert request("POST", b"{}")[0] == 401 and request("POST", b"{}", "xato")[0] == 401 and not calls

    # Ishchi: to'liq checkpoint. Har qadam alohida so'rov, holat faqat bazada
    assert "xush kelibsiz" in update(WORKER, text="/start", entities=[{"type": "bot_command", "offset": 0, "length": 6}])[0][1]["text"]
    assert "Qaysi obyektga" in update(WORKER, text="📍 Checkpoint qilish")[0][1]["text"]
    assert fsm_rows() == {f"fsm:{WORKER}:{WORKER}": '{"data": {}, "state": "CheckpointStates:selecting_object"}'}
    assert "Nurziyo 32" in update(WORKER, callback="select_object:1")[0][1]["text"]
    assert "Pelesos" in update(WORKER, callback="purpose:pelesos")[0][1]["text"]
    assert "rasm yuboring" in update(WORKER, location={"latitude": 41.3901, "longitude": 69.2701})[0][1]["text"]
    assert "faqat rasm" in update(WORKER, text="salom")[0][1]["text"]
    sb_time = "2026-12-28T07:00:00+00:00"
    insert = sb.table
    sb.table = lambda name: _with_created_at(insert(name), sb_time) if name == "checkpoints" else insert(name)
    done = update(WORKER, photo=[{"file_id": "RASM", "file_unique_id": "r", "width": 1, "height": 1}])
    sb.table = insert
    assert "Checkpoint qabul qilindi" in done[0][1]["text"]
    assert done[-1][0] == "sendPhoto" and done[-1][1]["photo"] == "RASM" and done[-1][1]["chat_id"] == "-100"
    row = sb.store["checkpoints"][0]
    assert (row["object_name"], row["status"], row["purpose"]) == ("Nurziyo 32", "Keldi", "Pelesos qilishga")
    assert fsm_rows() == {}

    # Admin: yangi obyekt qo'shish ham bir necha qadamdan iborat
    update(ADMIN, text="➕ Manzil qo'shish")
    assert "Yangi joy" in update(ADMIN, text="Yangi joy")[0][1]["text"]
    assert "muvaffaqiyatli" in update(ADMIN, text="41.3, 69.2")[0][1]["text"]
    assert sb.store["objects"][-1]["name"] == "Yangi joy" and fsm_rows() == {}

    # Obyektlar ro'yxati: har birining o'z ma'lumoti; ro'yxat uzun bo'lsa bir necha xabarga bo'linadi
    sb.store["checkpoints"][0]["created_at"] = datetime.now(timezone.utc).isoformat()
    [listing] = update(ADMIN, text="🏗 Obyektlar ro'yxati")
    first, second = listing[1]["text"].split("2. <b>")
    assert "Nurziyo 32" in first and "jami: 1 ta" in first and "Pelesos" in first
    assert "Yangi joy" in second and "checkpoint: Yo'q" in second and "jami: 0 ta" in second and "Jami: 2 ta" in second
    for n in range(40):
        sb.table("objects").insert({"name": f"Obyekt {n}", "latitude": 1.0, "longitude": 2.0}).execute()
    parts = [c[1]["text"] for c in update(ADMIN, text="🏗 Obyektlar ro'yxati")]
    assert len(parts) > 1 and all(len(p) < 4096 for p in parts) and "Jami: 42 ta" in parts[-1], [len(p) for p in parts]

    # Telegram ulanishni uzsa — qayta uriniladi; so'rov ketib bo'lgan bo'lsa — yo'q (xabar ikkilanmasin)
    reset = ClientConnectorError(SimpleNamespace(host="t", port=443, ssl=True, is_ssl=True), OSError(104, "reset"))
    network_errors.extend([reset, reset])
    assert [c[0] for c in update(WORKER, text="❓ Yordam")] == ["sendMessage"] and not network_errors
    network_errors.append(ServerDisconnectedError())
    assert update(WORKER, text="❓ Yordam") == [] and not network_errors

    # Ichki xatoda ham 200: Telegram bir xabarni qayta-qayta yubormaydi
    assert request("POST", b"buzuq", serverless.webhook_secret())[0] == 200

    # Env kiritilmagan bo'lsa aniq aytadi
    serverless.config.BOT_TOKEN = ""
    assert request("GET") == (503, b'{"ok": false, "env_yoq": ["BOT_TOKEN"]}')
    print("OK: Vercel testlari o'tdi")


def _with_created_at(query, value):
    original = query.insert
    query.insert = lambda payload: original({**payload, "created_at": value})
    return query


if __name__ == "__main__":
    main()
