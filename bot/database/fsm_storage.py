"""
FSM holatini Supabase'da saqlash (bot_settings jadvali, "fsm:" bilan boshlanadigan qatorlar).

Vercel'da har bir xabar alohida ishga tushadi, xotira saqlanib qolmaydi. Shuning uchun
"obyekt tanlandi", "rasm kutilyapti" kabi holatlar bazada turadi.
"""

import asyncio
import json
from typing import Any, Dict, Optional

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from bot.database.db import get_supabase

TABLE = "bot_settings"


class SupabaseStorage(BaseStorage):
    @staticmethod
    def _name(key: StorageKey, part: str) -> str:
        return f"fsm:{part}:{key.chat_id}:{key.user_id}"

    async def _read(self, name: str) -> Optional[str]:
        def run():
            res = get_supabase().table(TABLE).select("value").eq("key", name).execute()
            return res.data[0]["value"] if res.data else None

        return await asyncio.to_thread(run)

    async def _write(self, name: str, value: Optional[str]) -> None:
        def run():
            table = get_supabase().table(TABLE)
            if value is None:
                table.delete().eq("key", name).execute()
            else:
                table.upsert({"key": name, "value": value}).execute()

        await asyncio.to_thread(run)

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        value = state.state if isinstance(state, State) else state
        await self._write(self._name(key, "state"), value or None)

    async def get_state(self, key: StorageKey) -> Optional[str]:
        return await self._read(self._name(key, "state"))

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        await self._write(self._name(key, "data"), json.dumps(data) if data else None)

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        raw = await self._read(self._name(key, "data"))
        return json.loads(raw) if raw else {}

    async def close(self) -> None:
        pass
