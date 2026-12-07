import asyncio
import logging
from datetime import datetime

from pyrogram.enums import ChatType
from pytgcalls.exceptions import NoActiveGroupCall as GroupCallNotFound

import config
from AurixTunes import app
from AurixTunes.core.call import Aurix, autoend, counter
from AurixTunes.misc import db
from AurixTunes.utils.database import (
    get_client,
    is_active_chat,
    is_autoend,
    is_autoleave,
    set_loop,
)

_EMPTY_STRIKES = {}


async def auto_leave():
    while not await asyncio.sleep(900):
        from AurixTunes.core.userbot import assistants

        ender = await is_autoleave()
        if not ender:
            continue
        for num in assistants:
            client = await get_client(num)
            left = 0
            try:
                async for i in client.get_dialogs():
                    if i.chat.type in [
                        ChatType.SUPERGROUP,
                        ChatType.GROUP,
                        ChatType.CHANNEL,
                    ]:
                        if i.chat.id != config.LOG_GROUP_ID:
                            if left == 20:
                                continue
                            if not await is_active_chat(i.chat.id):
                                try:
                                    await client.leave_chat(i.chat.id)
                                    left += 1
                                except Exception as e:
                                    logging.error(f"Error leaving chat {i.chat.id}: {e}")
                                    continue
            except Exception as e:
                logging.error(f"Error processing dialogs: {e}")


asyncio.create_task(auto_leave())


async def auto_end():
    """
    Safe auto_end:
    - Actually respects timer expiration (previous bug ignored timer and killed songs at 60s!)
    - Requires 3 consecutive empty checks (3+ minutes with zero listeners) before leaving VC
    - Never kills an active song when listeners are present or get_participants glitches.
    """
    global autoend, counter
    while True:
        await asyncio.sleep(60)
        try:
            ender = await is_autoend()
            if not ender:
                continue
            keys_to_remove = []
            for chat_id in list(autoend.keys()):
                timer = autoend.get(chat_id)
                if not timer or datetime.now() < timer:
                    continue
                if not await is_active_chat(chat_id):
                    keys_to_remove.append(chat_id)
                    _EMPTY_STRIKES.pop(chat_id, None)
                    continue
                nocall = False
                try:
                    participants = await Aurix.call_listeners(chat_id)
                    users = len(participants) if participants is not None else 2
                except GroupCallNotFound:
                    users = 0
                    nocall = True
                except Exception:
                    # On transient PyTgCalls error, assume listeners exist — NEVER kill the song!
                    _EMPTY_STRIKES.pop(chat_id, None)
                    continue

                if users <= 1:
                    strikes = _EMPTY_STRIKES.get(chat_id, 0) + 1
                    _EMPTY_STRIKES[chat_id] = strikes
                    if strikes < 3 and not nocall:
                        continue
                    await set_loop(chat_id, 0)
                    keys_to_remove.append(chat_id)
                    _EMPTY_STRIKES.pop(chat_id, None)
                    try:
                        await Aurix.stop_stream(chat_id)
                    except Exception:
                        pass
                    try:
                        if not nocall:
                            await app.send_message(
                                chat_id,
                                "» ʙᴏᴛ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ ʟᴇғᴛ ᴠɪᴅᴇᴏᴄʜᴀᴛ ʙᴇᴄᴀᴜsᴇ ɴᴏ ᴏɴᴇ ᴡᴀs ʟɪsᴛᴇɴɪɴɢ ᴏɴ ᴠɪᴅᴇᴏᴄʜᴀᴛ.",
                            )
                    except Exception:
                        pass
                else:
                    _EMPTY_STRIKES.pop(chat_id, None)
            for chat_id in keys_to_remove:
                autoend.pop(chat_id, None)
        except Exception as e:
            logging.info(e)


asyncio.create_task(auto_end())
