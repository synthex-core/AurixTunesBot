from pyrogram import filters
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from AurixTunes import app
from AurixTunes.misc import SUDOERS
from AurixTunes.utils.database import (
    get_platform_states,
    set_all_platforms,
    set_platform_state,
)


def _clear_resolver_cache():
    try:
        from AurixTunes.platforms.Resolver import _RESOLVE_CACHE
        _RESOLVE_CACHE.clear()
    except Exception:
        pass


def _build_panel(states: dict):
    def _badge(flag: bool) -> str:
        return "✅ ᴏɴ" if flag else "❌ ᴏғғ"

    text = (
        "<b>˹Aᴜʀɪx ҳ Tᴜɴᴇꜱ˼ ᴘʟᴀᴛғᴏʀᴍ ᴄᴏɴᴛʀᴏʟ</b>\n\n"
        f"‣ <b>ꜱᴘᴏᴛɪғʏ</b> : {_badge(states.get('spotify', True))}\n"
        f"‣ <b>ʏᴏᴜᴛᴜʙᴇ</b> : {_badge(states.get('youtube', False))}\n"
        f"‣ <b>ᴊɪᴏꜱᴀᴀᴠɴ</b> : {_badge(states.get('saavn', False))}\n"
        f"‣ <b>ꜱᴏᴜɴᴅᴄʟᴏᴜᴅ</b> : {_badge(states.get('soundcloud', False))}\n\n"
        "<i>ᴛᴀᴘ ᴀɴʏ ᴘʟᴀᴛғᴏʀᴍ ʙᴇʟᴏᴡ ᴛᴏ ᴛᴜʀɴ ɪᴛ ᴏɴ ᴏʀ ᴏғғ.</i>"
    )
    buttons = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"🎵 ꜱᴘᴏᴛɪғʏ : {_badge(states.get('spotify', True))}",
                    callback_data="plat_toggle|spotify",
                ),
                InlineKeyboardButton(
                    f"▶️ ʏᴏᴜᴛᴜʙᴇ : {_badge(states.get('youtube', False))}",
                    callback_data="plat_toggle|youtube",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"🎧 ᴊɪᴏꜱᴀᴀᴠɴ : {_badge(states.get('saavn', False))}",
                    callback_data="plat_toggle|saavn",
                ),
                InlineKeyboardButton(
                    f"☁️ ꜱᴏᴜɴᴅᴄʟᴏᴜᴅ : {_badge(states.get('soundcloud', False))}",
                    callback_data="plat_toggle|soundcloud",
                ),
            ],
            [
                InlineKeyboardButton(
                    "🎯 ᴏɴʟʏ ꜱᴘᴏᴛɪғʏ",
                    callback_data="plat_preset|only_spotify",
                ),
                InlineKeyboardButton(
                    "🌐 ᴀʟʟ ᴏɴ",
                    callback_data="plat_preset|all_on",
                ),
            ],
            [
                InlineKeyboardButton("✖️ ᴄʟᴏꜱᴇ", callback_data="plat_close"),
            ],
        ]
    )
    return text, buttons


@app.on_message(filters.command(["platforms", "platform", "pmode"]) & SUDOERS)
async def platforms_menu_cmd(client, message: Message):
    states = await get_platform_states()
    text, buttons = _build_panel(states)
    await message.reply_text(text, reply_markup=buttons)


@app.on_callback_query(filters.regex(r"^plat_toggle\|") & SUDOERS)
async def platforms_toggle_cb(client, query: CallbackQuery):
    plat = query.data.split("|", 1)[1]
    states = await get_platform_states()
    new_val = not states.get(plat, False)
    updated = await set_platform_state(plat, new_val)
    _clear_resolver_cache()
    text, buttons = _build_panel(updated)
    try:
        await query.message.edit_text(text, reply_markup=buttons)
    except Exception:
        pass
    status_txt = "ᴏɴ" if new_val else "ᴏғғ"
    await query.answer(f"{plat.title()} : {status_txt}", show_alert=False)


@app.on_callback_query(filters.regex(r"^plat_preset\|") & SUDOERS)
async def platforms_preset_cb(client, query: CallbackQuery):
    preset = query.data.split("|", 1)[1]
    if preset == "only_spotify":
        updated = await set_all_platforms(
            {"spotify": True, "youtube": False, "saavn": False, "soundcloud": False}
        )
        msg = "ᴏɴʟʏ ꜱᴘᴏᴛɪғʏ ᴍᴏᴅᴇ ᴇɴᴀʙʟᴇᴅ!"
    else:
        updated = await set_all_platforms(
            {"spotify": True, "youtube": True, "saavn": True, "soundcloud": True}
        )
        msg = "ᴀʟʟ ᴘʟᴀᴛғᴏʀᴍꜱ ᴇɴᴀʙʟᴇᴅ!"
    _clear_resolver_cache()
    text, buttons = _build_panel(updated)
    try:
        await query.message.edit_text(text, reply_markup=buttons)
    except Exception:
        pass
    await query.answer(msg, show_alert=False)


@app.on_callback_query(filters.regex(r"^plat_close$") & SUDOERS)
async def platforms_close_cb(client, query: CallbackQuery):
    try:
        await query.message.delete()
    except Exception:
        pass
    await query.answer()
