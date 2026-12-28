"""
Botning Vercel varianti: doim ishlab turadigan jarayon yo'q, har bir so'rov alohida bajariladi.

- handle_update — Telegram yuborgan bitta xabar yoki tugma bosilishi.
- run_checks    — ping va jadval uchun: webhook joyida ekanini va jarima muddatlarini tekshiradi.

Render/Docker varianti (bot/main.py) o'zgarmagan.
"""

import asyncio
import hashlib
import hmac
import logging
import os
import sys
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError
from aiohttp import ClientConnectorError

from bot.config import get_settings
from bot.database.fsm_storage import SupabaseStorage
from bot.handlers import admin, checkpoint, fines, help, history, objects_list, settings, start
from bot.services import fine_scheduler
from bot.services.fine_service import FineService, now_local

config = get_settings()
logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

WEBHOOK_PATH = "/api/telegram"
# Ping tez-tez keladi, to'liq tekshiruv esa shuncha vaqtda bir marta bajariladi
CHECK_EVERY = timedelta(minutes=25)
CHECK_KEY = "last_check"

storage = SupabaseStorage()
dp = Dispatcher(storage=storage)
dp.include_routers(
    start.router,
    checkpoint.router,
    history.router,
    objects_list.router,
    help.router,
    settings.router,
    admin.router,
    fines.router,
)


class RetryConnect(BaseRequestMiddleware):
    """
    Telegram ba'zan ulanishni boshidayoq uzib qo'yadi ("Connection reset by peer"). Bu paytda so'rov
    hali yuborilmagan bo'ladi, shuning uchun qayta urinish xavfsiz: xabar ikki marta ketmaydi.
    """

    DELAYS = (0.1, 0.3, 0.7, 1.5, 3)

    async def __call__(self, make_request, bot, method):
        for delay in self.DELAYS:
            try:
                return await make_request(bot, method)
            except TelegramNetworkError as e:
                if not isinstance(e.__context__, ClientConnectorError):
                    raise
                logger.warning(f"Telegram'ga ulanib bo'lmadi, qayta urinilyapti: {method.__api_method__}")
                await asyncio.sleep(delay)
        return await make_request(bot, method)


def make_bot() -> Bot:
    bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(RetryConnect())
    return bot


def missing_env() -> List[str]:
    return [name for name in ("BOT_TOKEN", "SUPABASE_URL", "SUPABASE_KEY") if not getattr(config, name)]


def webhook_secret() -> str:
    """Telegram har so'rovda qaytaradigan maxfiy belgi — begonalar soxta xabar yubora olmasin."""
    return hashlib.sha256(f"webhook:{config.BOT_TOKEN}".encode()).hexdigest()


def secret_ok(received: Optional[str]) -> bool:
    return hmac.compare_digest(received or "", webhook_secret())


def webhook_url() -> Optional[str]:
    """Faqat asosiy (production) versiya webhook'ni o'ziga oladi — sinov versiyalari tegmaydi."""
    host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    if os.environ.get("VERCEL_ENV") != "production" or not host:
        return None
    return f"https://{host}{WEBHOOK_PATH}"


async def handle_update(update: Dict[str, Any]) -> None:
    storage.begin()
    async with make_bot() as bot:
        try:
            await dp.feed_raw_update(bot, update)
        finally:
            await storage.flush()


async def ensure_webhook(bot: Bot) -> Dict[str, Any]:
    """
    Webhook'ni har tekshiruvda qayta yozib qo'yadi (zararsiz). Boshqa joyda, masalan Render'da,
    botning eski nusxasi yonib webhook'ni tortib olsa ham, keyingi tekshiruvda qaytib keladi.
    """
    url = webhook_url()
    if url:
        await bot.set_webhook(url, secret_token=webhook_secret(), allowed_updates=dp.resolve_used_update_types())
    info = await bot.get_webhook_info()
    return {
        "joyida": bool(url) and info.url == url,
        "navbatda": info.pending_update_count,
        "oxirgi_xato": info.last_error_message,
    }


async def run_checks(now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or now_local()
    svc = FineService()
    last = svc.get_setting(CHECK_KEY)
    if last and now - datetime.fromisoformat(last) < CHECK_EVERY:
        return {"ok": True}
    async with make_bot() as bot:
        webhook = await ensure_webhook(bot)
        fines_ready = await fine_scheduler.tick(bot, now)
    # Xato bo'lsa bu yerga yetmaydi — keyingi ping qayta urinadi
    svc.set_setting(CHECK_KEY, now.isoformat())
    return {"ok": True, "webhook": webhook, "jarima_tizimi": fines_ready}
