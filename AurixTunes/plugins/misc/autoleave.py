import asyncio
from datetime import datetime
from pyrogram.enums import ChatType
import config
from AurixTunes import app
from AurixTunes.core.call import Aurix, autoend
from AurixTunes.misc import db
from AurixTunes.utils.database import get_client, is_active_chat, is_autoend


async def auto_leave():
    if config.AUTO_LEAVING_ASSISTANT:
        while not await asyncio.sleep(900):
            from AurixTunes.core.userbot import assistants
            for num in assistants:
                client = await get_client(num)
                left = 0
                try:
                    async for i in client.get_dialogs():
                        if i.chat.type in [ChatType.SUPERGROUP, ChatType.GROUP, ChatType.CHANNEL]:
                            if i.chat.id not in (config.LOG_GROUP_ID, -1001190342892, -1001733534088):
                                if left == 20:
                                    continue
                                if not await is_active_chat(i.chat.id):
                                    try:
                                        await client.leave_chat(i.chat.id)
                                        left += 1
                                    except Exception:
                                        continue
                except Exception:
                    pass


async def auto_end():
    empty_since = {}
    while not await asyncio.sleep(20):
        # 1. Standard autoend timer
        if await is_autoend():
            for chat_id in list(autoend.keys()):
                timer = autoend.get(chat_id)
                if not timer:
                    continue
                if datetime.now() > timer:
                    if not await is_active_chat(chat_id):
                        autoend.pop(chat_id, None)
                        continue
                    autoend.pop(chat_id, None)
                    try:
                        await Aurix.stop_stream(chat_id)
                    except Exception:
                        continue
                    try:
                        await app.send_message(
                            chat_id,
                            "» ʙᴏᴛ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ ʟᴇғᴛ ᴠɪᴅᴇᴏᴄʜᴀᴛ ʙᴇᴄᴀᴜsᴇ ɴᴏ ᴏɴᴇ ᴡᴀs ʟɪsᴛᴇɴɪɴɢ.",
                        )
                    except Exception:
                        continue

        # 2. Auto-leave silent/stuck/empty VCs after 60s
        for chat_id in list(db.keys()):
            if not db.get(chat_id):
                if await is_active_chat(chat_id):
                    try:
                        await Aurix.stop_stream(chat_id)
                    except Exception:
                        pass
                empty_since.pop(chat_id, None)
                continue
            try:
                from AurixTunes.utils.database import group_assistant
                ass = await group_assistant(Aurix, chat_id)
                participants = await ass.get_participants(chat_id)
                if participants is not None and len(participants) <= 1:
                    first = empty_since.setdefault(chat_id, datetime.now())
                    if (datetime.now() - first).total_seconds() >= 60:
                        empty_since.pop(chat_id, None)
                        await Aurix.stop_stream(chat_id)
                        try:
                            await app.send_message(
                                chat_id,
                                "» ɴᴏ ʟɪsᴛᴇɴᴇʀs ɪɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ — ᴀssɪsᴛᴀɴᴛ ʟᴇғᴛ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ.",
                            )
                        except Exception:
                            pass
                else:
                    empty_since.pop(chat_id, None)
            except Exception:
                pass


asyncio.create_task(auto_leave())
asyncio.create_task(auto_end())
