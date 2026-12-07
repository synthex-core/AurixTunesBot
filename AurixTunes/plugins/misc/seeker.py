import asyncio

from AurixTunes.misc import db
from AurixTunes.utils.database import get_active_chats, is_music_playing


async def timer():
    while True:
        await asyncio.sleep(1)
        try:
            active_chats = list(await get_active_chats())
            for chat_id in active_chats:
                try:
                    if not await is_music_playing(chat_id):
                        continue
                    playing = db.get(chat_id)
                    if not playing:
                        continue
                    current = playing[0]
                    duration = int(current.get("seconds") or 0)
                    if duration <= 0:
                        continue
                    if current.get("played", 0) >= duration:
                        continue
                    current["played"] = current.get("played", 0) + 1
                except Exception:
                    continue
        except Exception:
            continue


asyncio.create_task(timer())
