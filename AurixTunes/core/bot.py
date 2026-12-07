import asyncio
from pyrogram import Client, errors
from pyrogram.enums import ChatMemberStatus, ParseMode
from pyrogram.types import BotCommand, MenuButtonCommands

import config
from AurixTunes.logging import LOGGER


BOT_COMMANDS = [
    BotCommand("start", "sᴛᴀʀᴛ ᴀᴜʀɪx ᴛᴜɴᴇs ʙᴏᴛ"),
    BotCommand("help", "sʜᴏᴡ ᴀʟʟ ᴄᴏᴍᴍᴀɴᴅs & ʜᴇʟᴘ ᴍᴇɴᴜ"),
    BotCommand("play", "ᴘʟᴀʏ ʜᴅ ᴀᴜᴅɪᴏ sᴏɴɢ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ"),
    BotCommand("vplay", "ᴘʟᴀʏ ʜᴅ ᴠɪᴅᴇᴏ sᴏɴɢ ɪɴ ᴠᴏɪᴄᴇ ᴄʜᴀᴛ"),
    BotCommand("cplay", "ᴘʟᴀʏ ᴀᴜᴅɪᴏ ɪɴ ʟɪɴᴋᴇᴅ ᴄʜᴀɴɴᴇʟ ᴠᴄ"),
    BotCommand("cvplay", "ᴘʟᴀʏ ᴠɪᴅᴇᴏ ɪɴ ʟɪɴᴋᴇᴅ ᴄʜᴀɴɴᴇʟ ᴠᴄ"),
    BotCommand("playforce", "ғᴏʀᴄᴇ ᴘʟᴀʏ ᴀᴜᴅɪᴏ ɪᴍᴍᴇᴅɪᴀᴛᴇʟʏ"),
    BotCommand("vplayforce", "ғᴏʀᴄᴇ ᴘʟᴀʏ ᴠɪᴅᴇᴏ ɪᴍᴍᴇᴅɪᴀᴛᴇʟʏ"),
    BotCommand("pause", "ᴘᴀᴜsᴇ ᴄᴜʀʀᴇɴᴛ sᴛʀᴇᴀᴍ"),
    BotCommand("resume", "ʀᴇsᴜᴍᴇ ᴘᴀᴜsᴇᴅ sᴛʀᴇᴀᴍ"),
    BotCommand("skip", "sᴋɪᴘ ᴛᴏ ɴᴇxᴛ ᴛʀᴀᴄᴋ ɪɴ ǫᴜᴇᴜᴇ"),
    BotCommand("stop", "sᴛᴏᴘ ᴘʟᴀʏʙᴀᴄᴋ & ᴄʟᴇᴀʀ ǫᴜᴇᴜᴇ"),
    BotCommand("queue", "sʜᴏᴡ ʟɪᴠᴇ ᴘʟᴀʏᴇʀ & sᴏɴɢ ǫᴜᴇᴜᴇ"),
    BotCommand("loop", "ʟᴏᴏᴘ ᴄᴜʀʀᴇɴᴛ ᴛʀᴀᴄᴋ (1-10 / ᴅɪsᴀʙʟᴇ)"),
    BotCommand("seek", "sᴇᴇᴋ ғᴏʀᴡᴀʀᴅ ɪɴ sᴇᴄᴏɴᴅs"),
    BotCommand("seekback", "sᴇᴇᴋ ʙᴀᴄᴋᴡᴀʀᴅ ɪɴ sᴇᴄᴏɴᴅs"),
    BotCommand("speed", "ᴄᴏɴᴛʀᴏʟ ᴘʟᴀʏʙᴀᴄᴋ sᴘᴇᴇᴅ"),
    BotCommand("shuffle", "sʜᴜғғʟᴇ ǫᴜᴇᴜᴇᴅ ᴛʀᴀᴄᴋs"),
    BotCommand("channelplay", "ᴄᴏɴɴᴇᴄᴛ ᴀ ᴄʜᴀɴɴᴇʟ ғᴏʀ sᴛʀᴇᴀᴍɪɴɢ"),
    BotCommand("playmode", "ᴄᴏɴғɪɢᴜʀᴇ ɢʀᴏᴜᴘ ᴘʟᴀʏ ᴍᴏᴅᴇ"),
    BotCommand("auth", "ᴀᴜᴛʜᴏʀɪᴢᴇ ᴜsᴇʀ ғᴏʀ ᴀᴅᴍɪɴ ᴄᴏɴᴛʀᴏʟs"),
    BotCommand("unauth", "ʀᴇᴍᴏᴠᴇ ᴜsᴇʀ ғʀᴏᴍ ᴀᴜᴛʜ ʟɪsᴛ"),
    BotCommand("authlist", "ᴠɪᴇᴡ ᴀᴜᴛʜᴏʀɪᴢᴇᴅ ᴜsᴇʀs ʟɪsᴛ"),
    BotCommand("reload", "ʀᴇғʀᴇsʜ ᴄʜᴀᴛ ᴀᴅᴍɪɴ ᴄᴀᴄʜᴇ"),
    BotCommand("reboot", "ʀᴇʙᴏᴏᴛ ʙᴏᴛ ғᴏʀ ᴄᴜʀʀᴇɴᴛ ᴄʜᴀᴛ"),
    BotCommand("settings", "ᴏᴘᴇɴ ɪɴᴛᴇʀᴀᴄᴛɪᴠᴇ ɢʀᴏᴜᴘ sᴇᴛᴛɪɴɢs"),
    BotCommand("lang", "ᴄʜᴀɴɢᴇ ʙᴏᴛ ʟᴀɴɢᴜᴀɢᴇ"),
    BotCommand("ping", "ᴄʜᴇᴄᴋ ʙᴏᴛ ʟᴀᴛᴇɴᴄʏ & sʏsᴛᴇᴍ sᴛᴀᴛs"),
    BotCommand("stats", "ᴠɪᴇᴡ ᴏᴠᴇʀᴀʟʟ ʙᴏᴛ sᴛᴀᴛɪsᴛɪᴄs"),
    BotCommand("platforms", "ᴏᴡɴᴇʀ ᴘʟᴀᴛғᴏʀᴍ ᴏɴ/ᴏғғ ᴍᴇɴᴜ"),
    BotCommand("privacy", "ᴠɪᴇᴡ ᴘʀɪᴠᴀᴄʏ ᴘᴏʟɪᴄʏ"),
]


class Aurix(Client):
    def __init__(self):
        LOGGER(__name__).info("Starting Bot...")
        super().__init__(
            name="AurixTunes",
            api_id=config.API_ID,
            api_hash=config.API_HASH,
            bot_token=config.BOT_TOKEN,
            in_memory=True,
            parse_mode=ParseMode.HTML,
            max_concurrent_transmissions=10,
            sleep_threshold=60,
        )

    async def start(self):
        while True:
            try:
                await super().start()
                break
            except errors.FloodWait as fw:
                wait_sec = int(getattr(fw, "value", 60)) + 5
                LOGGER(__name__).warning(f"Telegram FloodWait on startup: sleeping {wait_sec}s...")
                await asyncio.sleep(wait_sec)
        self.id = self.me.id
        self.name = self.me.first_name
        self.username = self.me.username
        self.mention = self.me.mention

        # Register Full Small-Caps Telegram Bot Menu Button & Slash Commands
        try:
            await self.set_bot_commands(BOT_COMMANDS)
            await self.set_chat_menu_button(menu_button=MenuButtonCommands())
            LOGGER(__name__).info("Full Small-Caps bot menu button & 30 commands registered.")
        except Exception as ex:
            LOGGER(__name__).warning(f"Could not set bot menu commands: {ex}")

        try:
            await self.send_message(
                chat_id=config.LOG_GROUP_ID,
                text=f"<u><b>» {self.mention} ʙᴏᴛ sᴛᴀʀᴛᴇᴅ :</b></u>\n\nɪᴅ : <code>{self.id}</code>\nɴᴀᴍᴇ : {self.name}\nᴜsᴇʀɴᴀᴍᴇ : @{self.username}",
            )
        except (errors.ChannelInvalid, errors.PeerIdInvalid):
            LOGGER(__name__).error(
                "Bot has failed to access the log group/channel. Make sure that you have added your bot to your log group/channel."
            )
            exit()
        except Exception as ex:
            LOGGER(__name__).error(
                f"Bot has failed to access the log group/channel.\n  Reason : {type(ex).__name__}."
            )
            exit()

        a = await self.get_chat_member(config.LOG_GROUP_ID, self.id)
        if a.status != ChatMemberStatus.ADMINISTRATOR:
            LOGGER(__name__).error(
                "Please promote your bot as an admin in your log group/channel."
            )
            exit()
        LOGGER(__name__).info(f"Music Bot Started as {self.name}")

    async def stop(self):
        await super().stop()
