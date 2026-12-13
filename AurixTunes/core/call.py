import gc
import asyncio

try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

import os
import re
from datetime import datetime, timedelta
from typing import Union

from pyrogram import Client
from pyrogram.types import InlineKeyboardMarkup
from pytgcalls import PyTgCalls
from pytgcalls.exceptions import NoActiveGroupCall
from pytgcalls.types import (
    AudioQuality,
    ChatUpdate,
    MediaStream,
    StreamEnded,
    Update,
    VideoQuality,
)

import config
from AurixTunes import LOGGER, YouTube, app, userbot
from AurixTunes.misc import db
from AurixTunes.utils.database import (
    add_active_chat,
    add_active_video_chat,
    get_lang,
    get_loop,
    group_assistant,
    is_autoend,
    music_on,
    remove_active_chat,
    remove_active_video_chat,
    set_loop,
)
from AurixTunes.utils.exceptions import AssistantErr
from AurixTunes.utils.formatters import check_duration, seconds_to_min, speed_converter
from AurixTunes.utils.inline.play import stream_markup
from AurixTunes.utils.stream.autoclear import auto_clean
from AurixTunes.utils.thumbnails import gen_thumb
from strings import get_string

autoend = {}
counter = {}
_CHAT_LOCKS = {}


def _get_chat_lock(chat_id: int) -> asyncio.Lock:
    lock = _CHAT_LOCKS.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _CHAT_LOCKS[chat_id] = lock
    return lock


async def _safe_delete_msg(msg):
    if msg:
        try:
            await msg.delete()
        except Exception:
            pass


async def _prefetch_next(chat_id: int):
    """Pre-download the next queued track in background so transitions are 0ms & error-free."""
    try:
        q = db.get(chat_id)
        if not q or len(q) < 2:
            return
        nxt = q[1]
        if nxt.get("streamtype") == "video":
            return
        f_ref = nxt.get("file", "")
        vidid = nxt.get("vidid", "")
        if f_ref.startswith("vid_") and vidid:
            fpath, _ = await asyncio.wait_for(
                YouTube.download(vidid, None, videoid=True, video=False),
                timeout=12.0,
            )
            if fpath and os.path.isfile(fpath):
                nxt["file"] = fpath
                await _master_local_audio(fpath, video=False)
    except Exception:
        pass


async def _master_local_audio(path: str, video: bool = False) -> str:
    if video or not path or path.startswith("http") or not os.path.isfile(path): return path
    import hashlib,glob;d="/dev/shm/pcm";os.makedirs(d,exist_ok=True)
    o=f"{d}/{hashlib.md5(path.encode()).hexdigest()}.wav"
    if os.path.isfile(o) and os.path.getsize(o)>9999: return o
    p=await asyncio.create_subprocess_exec("ffmpeg","-y","-loglevel","error","-i",path,"-vn","-af","aresample=48000:async=1:first_pts=0,alimiter=limit=0.95:attack=5:release=50","-ar","48000","-ac","2","-c:a","pcm_s16le",o)
    await p.communicate()
    for x in sorted(glob.glob(f"{d}/*.wav"),key=os.path.getmtime)[:-20]:
        try: os.remove(x)
        except: pass
    return o if os.path.isfile(o) and os.path.getsize(o)>9999 else path


def _make_stream(path: str, video: bool = False, ffmpeg_params: str = None):
    if video:
        kwargs = {
            "audio_parameters": AudioQuality.STUDIO,
            "video_parameters": VideoQuality.HD_720p,
        }
        if ffmpeg_params:
            kwargs["ffmpeg_parameters"] = ffmpeg_params
        return MediaStream(path, **kwargs)

    kwargs = {"audio_parameters": AudioQuality.STUDIO}
    ignore_flag = getattr(getattr(MediaStream, "Flags", None), "IGNORE", None)
    if ignore_flag is not None:
        kwargs["video_flags"] = ignore_flag
    if ffmpeg_params:
        kwargs["ffmpeg_parameters"] = ffmpeg_params
    return MediaStream(path, **kwargs)


async def _clear_(chat_id):
    old_items = list(db.get(chat_id) or [])
    db[chat_id] = []
    for item in old_items:
        try:
            if item.get("mystic"):
                asyncio.create_task(_safe_delete_msg(item.get("mystic")))
            await auto_clean(item)
        except Exception:
            pass
    if not any(db.values()):
        gc.collect()
    await remove_active_video_chat(chat_id)
    await remove_active_chat(chat_id)


class Call:
    def __init__(self):
        # Reuse the single shared Assistant Client from userbot.py to prevent
        # simultaneous duplicate MTProto connections (406 AUTH_KEY_DUPLICATED / 401 AUTH_KEY_UNREGISTERED)
        self.userbot1 = userbot.one
        self.one = PyTgCalls(self.userbot1)
        self.userbot2 = userbot.two
        self.two = PyTgCalls(self.userbot2)
        self.userbot3 = userbot.three
        self.three = PyTgCalls(self.userbot3)
        self.userbot4 = userbot.four
        self.four = PyTgCalls(self.userbot4)
        self.userbot5 = userbot.five
        self.five = PyTgCalls(self.userbot5)

    async def pause_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        fn = getattr(assistant, "pause", None) or getattr(assistant, "pause_stream")
        await fn(chat_id)

    async def resume_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        fn = getattr(assistant, "resume", None) or getattr(assistant, "resume_stream")
        await fn(chat_id)

    async def call_listeners(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        return await assistant.get_participants(chat_id)

    async def stop_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        try:
            await _clear_(chat_id)
            await assistant.leave_call(chat_id)
        except Exception:
            pass

    async def stop_stream_force(self, chat_id: int):
        for flag, client in [
            (config.STRING1, self.one),
            (config.STRING2, self.two),
            (config.STRING3, self.three),
            (config.STRING4, self.four),
            (config.STRING5, self.five),
        ]:
            if flag:
                try:
                    await client.leave_call(chat_id)
                except Exception:
                    pass
        try:
            await _clear_(chat_id)
        except Exception:
            pass

    async def speedup_stream(self, chat_id: int, file_path, speed, playing):
        assistant = await group_assistant(self, chat_id)
        if str(speed) != "1.0":
            base = os.path.basename(file_path)
            chatdir = os.path.join(os.getcwd(), "playback", str(speed))
            os.makedirs(chatdir, exist_ok=True)
            out = os.path.join(chatdir, base)
            if not os.path.isfile(out):
                vs = {"0.5": 2.0, "0.75": 1.35, "1.5": 0.68, "2.0": 0.5}.get(str(speed), 1.0)
                proc = await asyncio.create_subprocess_shell(
                    cmd=(
                        f"ffmpeg -i {file_path} "
                        f"-filter:v setpts={vs}*PTS "
                        f"-filter:a atempo={speed} {out}"
                    ),
                    stdin=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
        else:
            out = file_path

        dur = int(await asyncio.get_event_loop().run_in_executor(None, check_duration, out))
        played, con_seconds = speed_converter(playing[0]["played"], speed)
        duration = seconds_to_min(dur)
        stream = _make_stream(
            out,
            video=(playing[0]["streamtype"] == "video"),
            ffmpeg_params=f"-ss {played} -to {duration}",
        )
        if str(db[chat_id][0]["file"]) == str(file_path):
            await assistant.play(chat_id, stream)
        else:
            raise AssistantErr("Umm")
        if str(db[chat_id][0]["file"]) == str(file_path):
            if not (playing[0]).get("old_dur"):
                db[chat_id][0]["old_dur"] = db[chat_id][0]["dur"]
                db[chat_id][0]["old_second"] = db[chat_id][0]["seconds"]
            db[chat_id][0]["played"] = con_seconds
            db[chat_id][0]["dur"] = duration
            db[chat_id][0]["seconds"] = dur
            db[chat_id][0]["speed_path"] = out
            db[chat_id][0]["speed"] = speed

    async def force_stop_stream(self, chat_id: int):
        assistant = await group_assistant(self, chat_id)
        try:
            check = db.get(chat_id)
            check.pop(0)
        except Exception:
            pass
        await remove_active_video_chat(chat_id)
        await remove_active_chat(chat_id)
        try:
            await assistant.leave_call(chat_id)
        except Exception:
            pass

    async def skip_stream(
        self,
        chat_id: int,
        link: str,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ):
        assistant = await group_assistant(self, chat_id)
        play_path = await _master_local_audio(link, video=bool(video))
        stream = _make_stream(play_path, video=bool(video))
        await assistant.play(chat_id, stream)

    async def seek_stream(self, chat_id, file_path, to_seek, duration, mode):
        assistant = await group_assistant(self, chat_id)
        stream = _make_stream(
            file_path,
            video=(mode == "video"),
            ffmpeg_params=f"-ss {to_seek} -to {duration}",
        )
        await assistant.play(chat_id, stream)

    async def stream_call(self, link):
        assistant = await group_assistant(self, config.LOG_GROUP_ID)
        await assistant.play(config.LOG_GROUP_ID, _make_stream(link, video=True))
        await asyncio.sleep(0.2)
        await assistant.leave_call(config.LOG_GROUP_ID)

    async def join_call(
        self,
        chat_id: int,
        original_chat_id: int,
        link,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ):
        async with _get_chat_lock(chat_id):
            return await self._join_call_locked(chat_id, original_chat_id, link, video=video, image=image)

    async def _join_call_locked(
        self,
        chat_id: int,
        original_chat_id: int,
        link,
        video: Union[bool, str] = None,
        image: Union[bool, str] = None,
    ):
        assistant = await group_assistant(self, chat_id)
        language = await get_lang(chat_id)
        _ = get_string(language)
        play_path = await _master_local_audio(link, video=bool(video))
        stream = _make_stream(play_path, video=bool(video))
        try:
            await assistant.play(chat_id, stream)
        except NoActiveGroupCall:
            raise AssistantErr(_["call_8"])
        except Exception as first_err:
            LOGGER(__name__).warning(f"join_call first attempt failed in {chat_id}: {type(first_err).__name__}: {first_err}")
            # Auto-heal stale VC / peer cache / TelegramServerError
            try:
                await assistant.leave_call(chat_id)
            except Exception:
                pass
            try:
                cli = getattr(assistant, "_app", None)
                if cli is not None:
                    await cli.get_chat(chat_id)
            except Exception:
                pass
            await asyncio.sleep(0.35)
            fallback_path = link if play_path != link else play_path
            try:
                await assistant.play(chat_id, _make_stream(fallback_path, video=bool(video)))
            except NoActiveGroupCall:
                raise AssistantErr(_["call_8"])
            except Exception as e:
                LOGGER(__name__).error(f"join_call retry failed in {chat_id}: {type(e).__name__}: {e}")
                err_name = type(e).__name__.lower()
                if "already" in err_name:
                    raise AssistantErr(_["call_9"])
                if "telegram" in err_name or "server" in err_name:
                    raise AssistantErr(_["call_10"])
                raise AssistantErr(f"{_['call_10']}\n<code>{e}</code>")

        await add_active_chat(chat_id)
        await music_on(chat_id)
        asyncio.create_task(_prefetch_next(chat_id))
        if video:
            await add_active_video_chat(chat_id)
        if await is_autoend():
            counter[chat_id] = {}
            try:
                users = len(await assistant.get_participants(chat_id))
                if users == 1:
                    autoend[chat_id] = datetime.now() + timedelta(minutes=5)
            except Exception:
                pass

    async def change_stream(self, client, chat_id):
        check = db.get(chat_id)
        popped = None
        loop = await get_loop(chat_id)
        try:
            if loop == 0:
                popped = check.pop(0)
            else:
                loop = loop - 1
                await set_loop(chat_id, loop)
            if popped and popped.get('mystic'):
                asyncio.create_task(_safe_delete_msg(popped.get('mystic')))
            await auto_clean(popped)
            if not check:
                await _clear_(chat_id)
                return await client.leave_call(chat_id)
        except Exception:
            try:
                await _clear_(chat_id)
                return await client.leave_call(chat_id)
            except Exception:
                return
        else:
            queued = check[0]["file"]
            language = await get_lang(chat_id)
            _ = get_string(language)
            title = (check[0]["title"]).title()
            user = check[0]["by"]
            original_chat_id = check[0]["chat_id"]
            streamtype = check[0]["streamtype"]
            videoid = check[0]["vidid"]
            db[chat_id][0]["played"] = 0
            exis = (check[0]).get("old_dur")
            if exis:
                db[chat_id][0]["dur"] = exis
                db[chat_id][0]["seconds"] = check[0]["old_second"]
                db[chat_id][0]["speed_path"] = None
                db[chat_id][0]["speed"] = 1.0
            video = str(streamtype) == "video"

            if "live_" in queued:
                n, link = await YouTube.video(videoid, True)
                if n == 0:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                try:
                    await client.play(chat_id, _make_stream(link, video=video))
                except Exception:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                img = await gen_thumb(videoid)
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=img,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        check[0]["dur"],
                        user,
                    ),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"
            elif "vid_" in queued:
                mystic = await app.send_message(original_chat_id, _["call_7"])
                try:
                    file_path, direct = await YouTube.download(
                        videoid, mystic, videoid=True, video=video
                    )
                except Exception:
                    return await mystic.edit_text(_["call_6"], disable_web_page_preview=True)
                try:
                    await asyncio.sleep(0.1)
                    play_path = await _master_local_audio(file_path, video=video)
                    await client.play(chat_id, _make_stream(play_path, video=video))
                except Exception:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                img = await gen_thumb(videoid)
                button = stream_markup(_, chat_id)
                await mystic.delete()
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=img,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{videoid}",
                        title[:23],
                        check[0]["dur"],
                        user,
                    ),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "stream"
                asyncio.create_task(_prefetch_next(chat_id))
            elif "index_" in queued:
                try:
                    await client.play(chat_id, _make_stream(videoid, video=video))
                except Exception:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    chat_id=original_chat_id,
                    photo=config.STREAM_IMG_URL,
                    caption=_["stream_2"].format(user),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "tg"
            else:
                try:
                    await asyncio.sleep(0.1)
                    play_path = await _master_local_audio(queued, video=video)
                    await client.play(chat_id, _make_stream(play_path, video=video))
                except Exception:
                    return await app.send_message(original_chat_id, text=_["call_6"])
                if videoid == "telegram":
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=config.TELEGRAM_AUDIO_URL if not video else config.TELEGRAM_VIDEO_URL,
                        caption=_["stream_1"].format(
                            config.SUPPORT_GROUP, title[:23], check[0]["dur"], user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                elif videoid in ("soundcloud", "saavn"):
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=config.SOUNCLOUD_IMG_URL,
                        caption=_["stream_1"].format(
                            config.SUPPORT_GROUP, title[:23], check[0]["dur"], user
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "tg"
                else:
                    img = await gen_thumb(videoid)
                    button = stream_markup(_, chat_id)
                    run = await app.send_photo(
                        chat_id=original_chat_id,
                        photo=img,
                        caption=_["stream_1"].format(
                            f"https://t.me/{app.username}?start=info_{videoid}",
                            title[:23],
                            check[0]["dur"],
                            user,
                        ),
                        reply_markup=InlineKeyboardMarkup(button),
                    )
                    db[chat_id][0]["mystic"] = run
                    db[chat_id][0]["markup"] = "stream"
                asyncio.create_task(_prefetch_next(chat_id))

    async def ping(self):
        pings = []
        for flag, client in [
            (config.STRING1, self.one),
            (config.STRING2, self.two),
            (config.STRING3, self.three),
            (config.STRING4, self.four),
            (config.STRING5, self.five),
        ]:
            if flag:
                p = client.ping
                if asyncio.iscoroutine(p):
                    p = await p
                pings.append(float(p or 0))
        return str(round(sum(pings) / len(pings), 3)) if pings else "0.0"

    async def start(self):
        LOGGER(__name__).info("Starting PyTgCalls v2 C++ Client...\n")
        if config.STRING1:
            await self.one.start()
        if config.STRING2:
            await self.two.start()
        if config.STRING3:
            await self.three.start()
        if config.STRING4:
            await self.four.start()
        if config.STRING5:
            await self.five.start()

    async def decorators(self):
        @self.one.on_update()
        @self.two.on_update()
        @self.three.on_update()
        @self.four.on_update()
        @self.five.on_update()
        async def unified_update_handler(client, update: Update):
            if isinstance(update, StreamEnded):
                # Ignore spurious VIDEO-only StreamEnded events (e.g. embedded album-art frame in MP3/M4A)
                st_type = str(getattr(update, "stream_type", "")).upper()
                cur_q = db.get(update.chat_id)
                if cur_q and cur_q[0].get("streamtype") == "audio" and "VIDEO" in st_type and "AUDIO" not in st_type:
                    return
                await self.change_stream(client, update.chat_id)
            elif isinstance(update, ChatUpdate):
                status = str(getattr(update, "status", "")).upper()
                if any(s in status for s in ("KICKED", "LEFT_GROUP", "CLOSED_VOICE_CHAT", "DISCARDED")):
                    await self.stop_stream(update.chat_id)


Aurix = Call()
