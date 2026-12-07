import asyncio
import sys

# Ensure uvloop and event loop are configured BEFORE importing pytgcalls or plugins
if sys.platform != "win32":
    try:
        import uvloop
        uvloop.install()
    except (ImportError, Exception):
        pass

try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

import importlib

from pyrogram import idle
from pytgcalls.exceptions import NoActiveGroupCall

import config
from AurixTunes import LOGGER, app, userbot
from AurixTunes.core.call import Aurix
from AurixTunes.misc import sudo
from AurixTunes.plugins import ALL_MODULES
from AurixTunes.utils.database import get_banned_users, get_gbanned
from config import BANNED_USERS




async def _auto_clean_downloads_loop():
    """Auto-delete old cached files in downloads/ (>20m or >150MB) without touching active VC streams."""
    import gc, os, time
    from AurixTunes.misc import db
    while True:
        await asyncio.sleep(600)
        try:
            dl_dir = "downloads"
            if not os.path.isdir(dl_dir):
                continue
            active_files = set()
            for q in db.values():
                for item in q or []:
                    fp = item.get("file")
                    if isinstance(fp, str):
                        active_files.add(os.path.abspath(fp))
            now = time.time()
            files = []
            total_bytes = 0
            for fn in os.listdir(dl_dir):
                full = os.path.abspath(os.path.join(dl_dir, fn))
                if not os.path.isfile(full) or full in active_files:
                    continue
                try:
                    st = os.stat(full)
                    if (now - st.st_mtime) > 1200:
                        os.remove(full)
                    else:
                        files.append((st.st_mtime, st.st_size, full))
                        total_bytes += st.st_size
                except Exception:
                    pass
            max_bytes = 150 * 1024 * 1024
            if total_bytes > max_bytes:
                files.sort(key=lambda x: x[0])
                for _mt, sz, full in files:
                    if total_bytes <= max_bytes:
                        break
                    try:
                        os.remove(full)
                        total_bytes -= sz
                    except Exception:
                        pass
            if not active_files:
                gc.collect()
        except Exception:
            pass

async def _keep_api_warm():
    """Keep Render Free Tier AurixYT-API awake 24/7 (pings /health every 9 mins)."""
    import aiohttp
    from AurixTunes.platforms.Youtube import _get_session as yt_sess, API_URL
    if not API_URL:
        return
    while True:
        await asyncio.sleep(540)
        try:
            s = await yt_sess()
            async with s.get(f"{API_URL}/health", timeout=aiohttp.ClientTimeout(total=10)) as r:
                await r.read()
        except Exception:
            pass

async def _warmup_connections():
    """Pre-warm HTTP keep-alive sessions & DNS/TLS for Saavn, YouTube & API on startup."""
    try:
        from AurixTunes.platforms.Saavn import _get_session as saavn_sess, SAAVN_API_BASES
        from AurixTunes.platforms.Youtube import _get_session as yt_sess, API_URL
        from AurixTunes import Spotify
        asyncio.create_task(Spotify.warmup())
        import aiohttp

        s1, s2 = await saavn_sess(), await yt_sess()
        urls = [f"{SAAVN_API_BASES[0]}/search/songs?query=test&limit=1", "https://www.youtube.com/generate_204"]
        if API_URL:
            urls.append(f"{API_URL}/health")

        async def _ping(sess, u):
            try:
                async with sess.get(u, timeout=aiohttp.ClientTimeout(total=4)) as r:
                    await r.read()
            except Exception:
                pass

        await asyncio.gather(
            _ping(s1, urls[0]),
            _ping(s2, urls[1]),
            *([_ping(s2, urls[2])] if len(urls) > 2 else []),
        )
    except Exception:
        pass


async def init():
    if (
        not config.STRING1
        and not config.STRING2
        and not config.STRING3
        and not config.STRING4
        and not config.STRING5
    ):
        LOGGER(__name__).error("Assistant client variables not defined, exiting...")
        exit()
    await sudo()
    try:
        users = await get_gbanned()
        for user_id in users:
            BANNED_USERS.add(user_id)
        users = await get_banned_users()
        for user_id in users:
            BANNED_USERS.add(user_id)
    except:
        pass
    await app.start()
    for all_module in ALL_MODULES:
        importlib.import_module("AurixTunes.plugins" + all_module)
    LOGGER("AurixTunes.plugins").info("Successfully Imported Modules...")
    await userbot.start()
    await Aurix.start()
    try:
        await Aurix.stream_call("https://te.legra.ph/file/29f784eb49d230ab62e9e.mp4")
    except NoActiveGroupCall:
        LOGGER("AurixTunes").warning(
            "Videochat not active in log group. Bot is ready to join group voice chats on command."
        )
    except Exception:
        pass
    await Aurix.decorators()
    asyncio.create_task(_warmup_connections())
    asyncio.create_task(_keep_api_warm())
    asyncio.create_task(_auto_clean_downloads_loop())
    from AurixTunes.platforms.Youtube import API_URL, API_KEY
    LOGGER("AurixTunes").info(f"API_URL status: {API_URL or 'NOT SET'} | API_KEY={'SET' if API_KEY else 'EMPTY'}")
    LOGGER("AurixTunes").info(
        "Aurix Tunes Started Successfully.\n\nUpdates: @AurixTunesUpdates | Support: @AurixTunesSupport"
    )
    await idle()
    await app.stop()
    await userbot.stop()
    LOGGER("AurixTunes").info("Stopping Aurix Tunes Bot...")


if __name__ == "__main__":
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    loop.run_until_complete(init())
