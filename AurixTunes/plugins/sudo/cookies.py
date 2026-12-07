import os
import aiohttp
from pyrogram import filters
from pyrogram.types import Message

import config
from AurixTunes import app
from AurixTunes.misc import SUDOERS
from AurixTunes.platforms.Youtube import API_KEY, API_URL, COOKIES_PATH


@app.on_message(filters.command(["setcookies", "addcookies"]) & SUDOERS)
async def set_cookies_cmd(client, message: Message):
    msg = await message.reply_text("⏳ <b>ᴜᴘʟᴏᴀᴅɪɴɢ ʏᴏᴜᴛᴜʙᴇ ᴄᴏᴏᴋɪᴇꜱ...</b>")
    raw_text = ""

    # Case 1: Reply to a cookies.txt document
    if message.reply_to_message and message.reply_to_message.document:
        doc = message.reply_to_message.document
        if doc.file_size and doc.file_size > 2 * 1024 * 1024:
            return await msg.edit_text("❌ <b>ғɪʟᴇ ᴛᴏᴏ ʟᴀʀɢᴇ (ᴍᴀx 2ᴍʙ).</b>")
        tmp_path = await message.reply_to_message.download()
        try:
            with open(tmp_path, "r", encoding="utf-8", errors="ignore") as f:
                raw_text = f.read()
        finally:
            try:
                if tmp_path and os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
    # Case 2: /setcookies <raw_url>
    elif len(message.command) >= 2 and message.command[1].startswith("http"):
        url = message.command[1].strip()
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.get(url, timeout=aiohttp.ClientTimeout(total=12)) as r:
                    if r.status == 200:
                        raw_text = await r.text()
        except Exception as e:
            return await msg.edit_text(f"❌ <b>ғᴀɪʟᴇᴅ ᴛᴏ ғᴇᴛᴄʜ ᴜʀʟ:</b> <code>{e}</code>")
    else:
        return await msg.edit_text(
            "<b>ᴜꜱᴀɢᴇ:</b>\n"
            "‣ ʀᴇᴘʟʏ ᴛᴏ <code>cookies.txt</code> ᴡɪᴛʜ <code>/setcookies</code>\n"
            "‣ ᴏʀ <code>/setcookies https://raw-link-to-cookies.txt</code>"
        )

    if not raw_text or len(raw_text.strip()) < 30:
        return await msg.edit_text("❌ <b>ɪɴᴠᴀʟɪᴅ ᴏʀ ᴇᴍᴘᴛʏ cookies.txt!</b>")

    # Save locally in Bot
    with open(COOKIES_PATH, "w", encoding="utf-8") as f:
        f.write(raw_text.strip() + "\n")

    # Also sync to live AurixYT-API!
    api_status = "⚠️ ɴᴏ ᴀᴘɪ ᴜʀʟ"
    if API_URL:
        try:
            params = {"api_key": API_KEY} if API_KEY else {}
            async with aiohttp.ClientSession() as sess:
                async with sess.post(
                    f"{API_URL}/admin/cookies",
                    params=params,
                    data=raw_text.encode("utf-8"),
                    headers={"Content-Type": "text/plain"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        api_status = "✅ ꜱʏɴᴄᴇᴅ ᴛᴏ ᴀᴜʀɪxʏᴛ-ᴀᴘɪ"
                    else:
                        api_status = f"❌ ᴀᴘɪ ʜᴛᴛᴘ {resp.status}"
        except Exception as e:
            api_status = f"❌ ᴀᴘɪ ᴇʀʀᴏʀ: {type(e).__name__}"

    await msg.edit_text(
        "<b>✅ ʏᴏᴜᴛᴜʙᴇ ᴄᴏᴏᴋɪᴇꜱ ᴄᴏɴғɪɢᴜʀᴇᴅ!</b>\n\n"
        f"‣ <b>ʙᴏᴛ ʟᴏᴄᴀʟ</b> : ✅ ꜱᴀᴠᴇᴅ ({len(raw_text)} ʙʏᴛᴇꜱ)\n"
        f"‣ <b>ᴀᴜʀɪxʏᴛ-ᴀᴘɪ</b> : {api_status}"
    )


@app.on_message(filters.command(["checkcookies", "cookies"]) & SUDOERS)
async def check_cookies_cmd(client, message: Message):
    local_ok = os.path.isfile(COOKIES_PATH) and os.path.getsize(COOKIES_PATH) > 30
    api_ok = "ᴜɴᴋɴᴏᴡɴ"
    if API_URL:
        try:
            async with aiohttp.ClientSession() as sess:
                async with sess.get(f"{API_URL}/health", timeout=aiohttp.ClientTimeout(total=8)) as r:
                    if r.status == 200:
                        d = await r.json(content_type=None)
                        api_ok = "✅ ᴏɴ" if d.get("cookies_configured") else "❌ ᴏғғ"
        except Exception:
            api_ok = "❌ ᴏғғʟɪɴᴇ"

    await message.reply_text(
        "<b>˹Aᴜʀɪx ҳ Tᴜɴᴇꜱ˼ ᴄᴏᴏᴋɪᴇꜱ ꜱᴛᴀᴛᴜꜱ</b>\n\n"
        f"‣ <b>ʙᴏᴛ ʟᴏᴄᴀʟ</b> : {'✅ ᴏɴ' if local_ok else '❌ ᴏғғ'}\n"
        f"‣ <b>ᴀᴜʀɪxʏᴛ-ᴀᴘɪ</b> : {api_ok}\n\n"
        "<i>ʀᴇᴘʟʏ ᴛᴏ <code>cookies.txt</code> ᴡɪᴛʜ <code>/setcookies</code> ᴛᴏ ᴜᴘᴅᴀᴛᴇ.</i>"
    )
