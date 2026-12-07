from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from pyrogram.enums import ParseMode
from AurixTunes import app
import config

TEXT = f"""
🔒 **ᴘʀɪᴠᴀᴄʏ ᴘᴏʟɪᴄʏ ғᴏʀ {app.mention} !**

ʏᴏᴜʀ ᴘʀɪᴠᴀᴄʏ ɪs ɪᴍᴘᴏʀᴛᴀɴᴛ ᴛᴏ ᴜs. ᴛᴏ ʟᴇᴀʀɴ ᴍᴏʀᴇ ᴀʙᴏᴜᴛ ʜᴏᴡ ᴡᴇ ᴄᴏʟʟᴇᴄᴛ, ᴜsᴇ, ᴀɴᴅ ᴘʀᴏᴛᴇᴄᴛ ʏᴏᴜʀ ᴅᴀᴛᴀ, ᴘʟᴇᴀsᴇ ʀᴇᴠɪᴇᴡ ᴏᴜʀ ᴘʀɪᴠᴀᴄʏ ᴘᴏʟɪᴄʏ ʜᴇʀᴇ : [ᴘʀɪᴠᴀᴄʏ ᴘᴏʟɪᴄʏ]({config.PRIVACY_LINK}).

ɪғ ʏᴏᴜ ʜᴀᴠᴇ ᴀɴʏ ǫᴜᴇsᴛɪᴏɴs ᴏʀ ᴄᴏɴᴄᴇʀɴs, ғᴇᴇʟ ғʀᴇᴇ ᴛᴏ ʀᴇᴀᴄʜ ᴏᴜᴛ ᴛᴏ ᴏᴜʀ [sᴜᴘᴘᴏʀᴛ ᴛᴇᴀᴍ]({config.SUPPORT_GROUP}).
"""


@app.on_message(filters.command("privacy"))
async def privacy(client, message: Message):
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("˹ ᴘʀɪᴠᴀᴄʏ ᴘᴏʟɪᴄʏ ˼", url=config.PRIVACY_LINK),
                InlineKeyboardButton("˹ sᴜᴘᴘᴏʀᴛ ˼", url=config.SUPPORT_GROUP),
            ]
        ]
    )
    await message.reply_text(
        TEXT,
        reply_markup=keyboard,
        parse_mode=ParseMode.MARKDOWN,
        disable_web_page_preview=True,
    )
