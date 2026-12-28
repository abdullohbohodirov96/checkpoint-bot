"""
FSM holatini Supabase'da saqlash (bot_settings jadvali, "fsm:" bilan boshlanadigan qatorlar).

Vercel'da har bir xabar alohida ishga tushadi, xotira saqlanib qolmaydi. Shuning uchun
"obyekt tanlandi", "rasm kutilyapti" kabi holatlar bazada turadi.

Baza uzoqda (har so'rov ~0,3 soniya), shuning uchun bitta xabar davomida holat bir marta
o'qiladi va faqat o'zgargan bo'lsa oxirida bir marta yoziladi: begin() → ... → flush().
"""

import asyncio
import json
from contextvars import ContextVar
from typing import Any, Dict, Optional

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from bot.database.db import get_supabase

TABLE = "bot_settings"

# Joriy xabarga tegishli holatlar: {qator nomi: {"saved": bazadagisi, "state": ..., "data": ...}}
_rows: ContextVar[Dict[str, Dict[str, Any]]] = ContextVar("fsm_rows")


def _dump(row: Dict[str, Any]) -> Optional[str]:
    """Bazaga yoziladigan matn. Holat ham, ma'lumot ham bo'sh bo'lsa None (qator kerak emas)."""
    if not row["state"] and not row["data"]:
        return None
    return json.dumps({"state": row["state"], "data": row["data"]}, sort_keys=True)


class SupabaseStorage(BaseStorage):
    def begin(self) -> None:
        _rows.set({})

    async def flush(self) -> None:
        for name, row in _rows.get().items():
            value = _dump(row)
            if value != row["saved"]:
                await asyncio.to_thread(self._save, name, value)
                row["saved"] = value

    @staticmethod
    def _load(name: str) -> Optional[str]:
        res = get_supabase().table(TABLE).select("value").eq("key", name).execute()
        return res.data[0]["value"] if res.data else None

    @staticmethod
    def _save(name: str, value: Optional[str]) -> None:
        table = get_supabase().table(TABLE)
        if value is None:
            table.delete().eq("key", name).execute()
        else:
            table.upsert({"key": name, "value": value}).execute()

    async def _row(self, key: StorageKey) -> Dict[str, Any]:
        rows = _rows.get()
        name = f"fsm:{key.chat_id}:{key.user_id}"
        if name not in rows:
            saved = await asyncio.to_thread(self._load, name)
            content = json.loads(saved) if saved else {"state": None, "data": {}}
            rows[name] = {"saved": saved, **content}
        return rows[name]

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        (await self._row(key))["state"] = state.state if isinstance(state, State) else state

    async def get_state(self, key: StorageKey) -> Optional[str]:
        return (await self._row(key))["state"]

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        (await self._row(key))["data"] = dict(data)

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        return dict((await self._row(key))["data"])

    async def close(self) -> None:
        pass
