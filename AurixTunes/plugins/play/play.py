import asyncio
import random
import string

from pyrogram import filters
from pyrogram.types import InlineKeyboardMarkup, InputMediaPhoto, Message
from pytgcalls.exceptions import NoActiveGroupCall

import config
from AurixTunes import Apple, Resso, Resolver, Saavn, SoundCloud, Spotify, Telegram, YouTube, app
from AurixTunes.core.call import Aurix
from AurixTunes.utils import seconds_to_min, time_to_seconds
from AurixTunes.utils.channelplay import get_channeplayCB
from AurixTunes.utils.decorators.language import languageCB
from AurixTunes.utils.decorators.play import PlayWrapper
from AurixTunes.utils.formatters import formats
from AurixTunes.utils.inline import (
    botplaylist_markup,
    livestream_markup,
    playlist_markup,
    slider_markup,
    track_markup,
)
from AurixTunes.utils.logger import play_logs
from AurixTunes.utils.stream.stream import stream
from config import BANNED_USERS, lyrical


@app.on_message(
    filters.command(
        [
            "play",
            "vplay",
            "cplay",
            "cvplay",
            "playforce",
            "vplayforce",
            "cplayforce",
            "cvplayforce",
        ],
        prefixes=["/", "!", "%", ",", "", ".", "@", "#"],
    )
    & filters.group
    & ~BANNED_USERS
)
@PlayWrapper
async def play_commnd(
    client,
    message: Message,
    _,
    chat_id,
    video,
    channel,
    playmode,
    url,
    fplay,
):
    # Fire '🔎' reply as a concurrent task so search starts at 0ms instead of waiting for Telegram!
    _mystic_task = asyncio.create_task(
        message.reply_text(_["play_2"].format(channel) if channel else _["play_1"])
    )
    plist_id = None
    slider = None
    plist_type = None
    spotify = None
    user_id = message.from_user.id
    user_name = message.from_user.mention

    audio_telegram = (
        (message.reply_to_message.audio or message.reply_to_message.voice)
        if message.reply_to_message
        else None
    )
    video_telegram = (
        (message.reply_to_message.video or message.reply_to_message.document)
        if message.reply_to_message
        else None
    )
    if audio_telegram:
        mystic = await _mystic_task
        if audio_telegram.file_size > 104857600:
            return await mystic.edit_text(_["play_5"])
        if audio_telegram.duration > config.DURATION_LIMIT:
            return await mystic.edit_text(
                _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
            )
        file_path = await Telegram.get_filepath(audio=audio_telegram)
        if await Telegram.download(_, message, mystic, file_path):
            message_link = await Telegram.get_link(message)
            file_name = await Telegram.get_filename(audio_telegram, audio=True)
            dur = await Telegram.get_duration(audio_telegram, file_path)
            details = {
                "title": file_name,
                "link": message_link,
                "path": file_path,
                "dur": dur,
            }
            try:
                await stream(
                    _,
                    mystic,
                    user_id,
                    details,
                    chat_id,
                    user_name,
                    message.chat.id,
                    streamtype="telegram",
                    forceplay=fplay,
                )
            except Exception as e:
                ex_type = type(e).__name__
                err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                return await mystic.edit_text(err)
            return await mystic.delete()
        return

    elif video_telegram:
        mystic = await _mystic_task
        if message.reply_to_message.document:
            try:
                ext = video_telegram.file_name.split(".")[-1]
                if ext.lower() not in formats:
                    return await mystic.edit_text(
                        _["play_7"].format(f"{' | '.join(formats)}")
                    )
            except Exception:
                return await mystic.edit_text(
                    _["play_7"].format(f"{' | '.join(formats)}")
                )
        if video_telegram.file_size > config.TG_VIDEO_FILESIZE_LIMIT:
            return await mystic.edit_text(_["play_8"])
        file_path = await Telegram.get_filepath(video=video_telegram)
        if await Telegram.download(_, message, mystic, file_path):
            message_link = await Telegram.get_link(message)
            file_name = await Telegram.get_filename(video_telegram)
            dur = await Telegram.get_duration(video_telegram, file_path)
            details = {
                "title": file_name,
                "link": message_link,
                "path": file_path,
                "dur": dur,
            }
            try:
                await stream(
                    _,
                    mystic,
                    user_id,
                    details,
                    chat_id,
                    user_name,
                    message.chat.id,
                    video=True,
                    streamtype="telegram",
                    forceplay=fplay,
                )
            except Exception as e:
                ex_type = type(e).__name__
                err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                return await mystic.edit_text(err)
            return await mystic.delete()
        return

    elif url:
        mystic = await _mystic_task
        if await YouTube.exists(url):
            if "playlist" in url:
                try:
                    details = await YouTube.playlist(
                        url,
                        config.PLAYLIST_FETCH_LIMIT,
                        message.from_user.id,
                    )
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "yt"
                plist_id = (url.split("=")[1]).split("&")[0] if "&" in url else url.split("=")[1]
                img = config.PLAYLIST_IMG_URL
                cap = _["play_9"]
            else:
                try:
                    details, track_id = await YouTube.track(url)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details or not track_id:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "youtube"
                details["matched_via"] = "YouTube"
                img = details.get("thumb") or config.STREAM_IMG_URL
                cap = _["play_10"].format(details["title"], details.get("duration_min") or "0:00")

        elif await Spotify.valid(url):
            spotify = True
            url = await Spotify.resolve_short_url(url)
            if "track" in url:
                try:
                    res = await Spotify.track(url, video=bool(video))
                    if not res:
                        return await mystic.edit_text(_["play_3"])
                    details, track_id = res
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                streamtype = details.get("streamtype", "youtube")
                img = details.get("thumb") or config.STREAM_IMG_URL
                cap = _["play_10"].format(details["title"], details["duration_min"])
            elif "playlist" in url:
                try:
                    details, plist_id = await Spotify.playlist(url)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "spplay"
                img = config.SPOTIFY_PLAYLIST_IMG_URL
                cap = _["play_11"].format(app.mention, message.from_user.mention)
            elif "album" in url:
                try:
                    details, plist_id = await Spotify.album(url)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "spalbum"
                img = config.SPOTIFY_ALBUM_IMG_URL
                cap = _["play_11"].format(app.mention, message.from_user.mention)
            elif "artist" in url:
                try:
                    details, plist_id = await Spotify.artist(url)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "spartist"
                img = config.SPOTIFY_ARTIST_IMG_URL
                cap = _["play_11"].format(app.mention, message.from_user.mention)
            else:
                return await mystic.edit_text(_["play_15"])

        elif await Apple.valid(url):
            if "album" in url or "song" in url:
                try:
                    res = await Apple.track(url, video=bool(video))
                    if not res:
                        return await mystic.edit_text(_["play_3"])
                    details, track_id = res
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                streamtype = details.get("streamtype", "youtube")
                img = details.get("thumb") or config.STREAM_IMG_URL
                cap = _["play_10"].format(details["title"], details["duration_min"])
            elif "playlist" in url:
                spotify = True
                try:
                    details, plist_id = await Apple.playlist(url)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "apple"
                cap = _["play_12"].format(app.mention, message.from_user.mention)
                img = config.PLAYLIST_IMG_URL
            else:
                return await mystic.edit_text(_["play_3"])

        elif await Resso.valid(url):
            try:
                res = await Resso.track(url, video=bool(video))
                if not res:
                    return await mystic.edit_text(_["play_3"])
                details, track_id = res
            except Exception:
                return await mystic.edit_text(_["play_3"])
            streamtype = details.get("streamtype", "youtube")
            img = details.get("thumb") or config.STREAM_IMG_URL
            cap = _["play_10"].format(details["title"], details["duration_min"])

        elif await Saavn.valid(url):
            if "/album/" in url or "/playlist/" in url or "/featured/" in url:
                spotify = True
                try:
                    details, plist_id = await Saavn.playlist(url, config.PLAYLIST_FETCH_LIMIT)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "saavn"
                img = config.PLAYLIST_IMG_URL
                cap = _["play_12"].format(app.mention, message.from_user.mention)
            else:
                try:
                    res = await Saavn.track(url)
                    if not res:
                        return await mystic.edit_text(_["play_3"])
                    details, track_id = res
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if details.get("duration_sec", 0) > config.DURATION_LIMIT:
                    return await mystic.edit_text(
                        _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
                    )
                try:
                    await stream(
                        _,
                        mystic,
                        user_id,
                        details,
                        chat_id,
                        user_name,
                        message.chat.id,
                        streamtype="saavn",
                        forceplay=fplay,
                    )
                except Exception as e:
                    ex_type = type(e).__name__
                    err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                    return await mystic.edit_text(err)
                await mystic.delete()
                return await play_logs(message, streamtype="JioSaavn")

        elif await SoundCloud.valid(url):
            if await SoundCloud.is_playlist(url):
                spotify = True
                try:
                    details, plist_id = await SoundCloud.playlist(url, config.PLAYLIST_FETCH_LIMIT)
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if not details:
                    return await mystic.edit_text(_["play_3"])
                streamtype = "playlist"
                plist_type = "sc"
                img = config.SOUNCLOUD_IMG_URL
                cap = _["play_12"].format(app.mention, message.from_user.mention)
            else:
                try:
                    res = await SoundCloud.search(url)
                    if not res:
                        res = await SoundCloud.download(url)
                    if not res:
                        return await mystic.edit_text(_["play_3"])
                    details, _id = res
                except Exception:
                    return await mystic.edit_text(_["play_3"])
                if details.get("duration_sec", 0) > config.DURATION_LIMIT:
                    return await mystic.edit_text(
                        _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
                    )
                try:
                    await stream(
                        _,
                        mystic,
                        user_id,
                        details,
                        chat_id,
                        user_name,
                        message.chat.id,
                        streamtype="soundcloud",
                        forceplay=fplay,
                    )
                except Exception as e:
                    ex_type = type(e).__name__
                    err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                    return await mystic.edit_text(err)
                await mystic.delete()
                return await play_logs(message, streamtype="SoundCloud")

        elif await Resolver.is_generic_media_url(url):
            try:
                res = await Resolver.download_generic_url(url, video=bool(video))
                if not res:
                    return await mystic.edit_text(_["play_3"])
                details, _path = res
            except Exception:
                return await mystic.edit_text(_["play_3"])
            if details.get("duration_sec", 0) > config.DURATION_LIMIT:
                return await mystic.edit_text(
                    _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
                )
            try:
                await stream(
                    _,
                    mystic,
                    user_id,
                    details,
                    chat_id,
                    user_name,
                    message.chat.id,
                    streamtype="soundcloud",
                    forceplay=fplay,
                )
            except Exception as e:
                ex_type = type(e).__name__
                err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                return await mystic.edit_text(err)
            await mystic.delete()
            return await play_logs(message, streamtype=details.get("platform", "External"))

        else:
            try:
                await Aurix.stream_call(url)
            except NoActiveGroupCall:
                await mystic.edit_text(_["black_9"])
                return await app.send_message(
                    chat_id=config.LOG_GROUP_ID,
                    text=_["play_17"],
                )
            except Exception as e:
                return await mystic.edit_text(_["general_2"].format(type(e).__name__))
            await mystic.edit_text(_["str_2"])
            try:
                await stream(
                    _,
                    mystic,
                    message.from_user.id,
                    url,
                    chat_id,
                    message.from_user.first_name,
                    message.chat.id,
                    video=video,
                    streamtype="index",
                    forceplay=fplay,
                )
            except Exception as e:
                ex_type = type(e).__name__
                err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
                return await mystic.edit_text(err)
            return await play_logs(message, streamtype="M3u8 or Index Link")

    else:
        if len(message.command) < 2:
            mystic = await _mystic_task
            buttons = botplaylist_markup(_)
            return await mystic.edit_text(
                _["play_18"],
                reply_markup=InlineKeyboardMarkup(buttons),
            )
        query = message.text.split(None, 1)[1]
        if "-v" in query:
            query = query.replace("-v", "").strip()

        try:
            resolved, mystic = await asyncio.gather(
                Resolver.resolve_track(query, video=bool(video)),
                _mystic_task,
            )
        except Exception:
            resolved = None
            mystic = await _mystic_task

        if not resolved:
            return await mystic.edit_text(_["play_3"])

        details, track_id, streamtype = resolved
        details["orig_query"] = query
        slider = True if streamtype == "youtube" else False
        img = details.get("thumb") or config.STREAM_IMG_URL
        cap = _["play_10"].format(
            details.get("title", "Unknown"),
            details.get("duration_min", "0:00"),
        )

    if streamtype in ("saavn", "soundcloud"):
        duration_sec = int(details.get("duration_sec") or 0)
        if duration_sec == 0 and details.get("duration_min"):
            try:
                duration_sec = time_to_seconds(details["duration_min"])
            except Exception:
                duration_sec = 0
        if duration_sec > config.DURATION_LIMIT:
            return await mystic.edit_text(
                _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
            )
        try:
            await stream(
                _,
                mystic,
                user_id,
                details,
                chat_id,
                user_name,
                message.chat.id,
                video=None,
                streamtype=streamtype,
                forceplay=fplay,
            )
        except Exception as e:
            ex_type = type(e).__name__
            err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
            return await mystic.edit_text(err)
        asyncio.create_task(mystic.delete())
        asyncio.create_task(play_logs(message, streamtype=streamtype.title()))
        return

    if str(playmode) == "Direct":
        if not plist_type:
            if details.get("duration_min"):
                duration_sec = time_to_seconds(details["duration_min"])
                if duration_sec > config.DURATION_LIMIT:
                    return await mystic.edit_text(
                        _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
                    )
            else:
                buttons = livestream_markup(
                    _,
                    track_id,
                    user_id,
                    "v" if video else "a",
                    "c" if channel else "g",
                    "f" if fplay else "d",
                )
                return await mystic.edit_text(
                    _["play_13"],
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
        try:
            await stream(
                _,
                mystic,
                user_id,
                details,
                chat_id,
                user_name,
                message.chat.id,
                video=video,
                streamtype=streamtype,
                spotify=spotify,
                forceplay=fplay,
            )
        except Exception as e:
            ex_type = type(e).__name__
            err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
            return await mystic.edit_text(err)
        asyncio.create_task(mystic.delete())
        asyncio.create_task(play_logs(message, streamtype=details.get("matched_via") or streamtype))
        return
    else:
        if plist_type:
            ran_hash = "".join(
                random.choices(string.ascii_uppercase + string.digits, k=10)
            )
            lyrical[ran_hash] = plist_id
            buttons = playlist_markup(
                _,
                ran_hash,
                message.from_user.id,
                plist_type,
                "c" if channel else "g",
                "f" if fplay else "d",
            )
            await mystic.delete()
            await message.reply_photo(
                photo=img,
                caption=cap,
                reply_markup=InlineKeyboardMarkup(buttons),
            )
            return await play_logs(message, streamtype=f"Playlist : {plist_type}")
        else:
            if slider:
                buttons = slider_markup(
                    _,
                    track_id,
                    message.from_user.id,
                    query,
                    0,
                    "c" if channel else "g",
                    "f" if fplay else "d",
                )
                await mystic.delete()
                await message.reply_photo(
                    photo=details["thumb"],
                    caption=_["play_10"].format(
                        details["title"].title(),
                        details["duration_min"],
                    ),
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
                return await play_logs(message, streamtype="Searched on Youtube")
            else:
                buttons = track_markup(
                    _,
                    track_id,
                    message.from_user.id,
                    "c" if channel else "g",
                    "f" if fplay else "d",
                )
                await mystic.delete()
                await message.reply_photo(
                    photo=img,
                    caption=cap,
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
                return await play_logs(message, streamtype="URL Searched Inline")


@app.on_callback_query(filters.regex("MusicStream") & ~BANNED_USERS)
@languageCB
async def play_music(client, CallbackQuery, _):
    callback_data = CallbackQuery.data.strip()
    callback_request = callback_data.split(None, 1)[1]
    vidid, user_id, mode, cplay, fplay = callback_request.split("|")
    if CallbackQuery.from_user.id != int(user_id):
        try:
            return await CallbackQuery.answer(_["playcb_1"], show_alert=True)
        except Exception:
            return
    try:
        chat_id, channel = await get_channeplayCB(_, cplay, CallbackQuery)
    except Exception:
        return
    user_name = CallbackQuery.from_user.first_name
    try:
        await CallbackQuery.message.delete()
        await CallbackQuery.answer()
    except Exception:
        pass
    mystic = await CallbackQuery.message.reply_text(
        _["play_2"].format(channel) if channel else _["play_1"]
    )
    try:
        details, track_id = await YouTube.track(vidid, True)
    except Exception:
        return await mystic.edit_text(_["play_3"])
    if details["duration_min"]:
        duration_sec = time_to_seconds(details["duration_min"])
        if duration_sec > config.DURATION_LIMIT:
            return await mystic.edit_text(
                _["play_6"].format(config.DURATION_LIMIT_MIN, app.mention)
            )
    else:
        buttons = livestream_markup(
            _,
            track_id,
            CallbackQuery.from_user.id,
            mode,
            "c" if cplay == "c" else "g",
            "f" if fplay else "d",
        )
        return await mystic.edit_text(
            _["play_13"],
            reply_markup=InlineKeyboardMarkup(buttons),
        )
    video = True if mode == "v" else None
    ffplay = True if fplay == "f" else None
    try:
        await stream(
            _,
            mystic,
            CallbackQuery.from_user.id,
            details,
            chat_id,
            user_name,
            CallbackQuery.message.chat.id,
            video,
            streamtype="youtube",
            forceplay=ffplay,
        )
    except Exception as e:
        ex_type = type(e).__name__
        err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
        return await mystic.edit_text(err)
    return await mystic.delete()


@app.on_callback_query(filters.regex("AnonymousAdmin") & ~BANNED_USERS)
async def anonymous_check(client, CallbackQuery):
    try:
        await CallbackQuery.answer(
            "» ʀᴇᴠᴇʀᴛ ʙᴀᴄᴋ ᴛᴏ ᴜsᴇʀ ᴀᴄᴄᴏᴜɴᴛ :\n\nᴏᴘᴇɴ ʏᴏᴜʀ ɢʀᴏᴜᴘ sᴇᴛᴛɪɴɢs.\n-> ᴀᴅᴍɪɴɪsᴛʀᴀᴛᴏʀs\n-> ᴄʟɪᴄᴋ ᴏɴ ʏᴏᴜʀ ɴᴀᴍᴇ\n-> ᴜɴᴄʜᴇᴄᴋ ᴀɴᴏɴʏᴍᴏᴜs ᴀᴅᴍɪɴ ᴘᴇʀᴍɪssɪᴏɴs.",
            show_alert=True,
        )
    except Exception:
        pass


@app.on_callback_query(filters.regex("AurixPlaylists") & ~BANNED_USERS)
@languageCB
async def play_playlists_command(client, CallbackQuery, _):
    callback_data = CallbackQuery.data.strip()
    callback_request = callback_data.split(None, 1)[1]
    videoid, user_id, ptype, mode, cplay, fplay = callback_request.split("|")
    if CallbackQuery.from_user.id != int(user_id):
        try:
            return await CallbackQuery.answer(_["playcb_1"], show_alert=True)
        except Exception:
            return
    try:
        chat_id, channel = await get_channeplayCB(_, cplay, CallbackQuery)
    except Exception:
        return
    user_name = CallbackQuery.from_user.first_name
    await CallbackQuery.message.delete()
    try:
        await CallbackQuery.answer()
    except Exception:
        pass
    mystic = await CallbackQuery.message.reply_text(
        _["play_2"].format(channel) if channel else _["play_1"]
    )
    videoid = lyrical.get(videoid)
    video = True if mode == "v" else None
    ffplay = True if fplay == "f" else None
    spotify = True
    result = []
    if ptype == "yt":
        spotify = False
        try:
            result = await YouTube.playlist(
                videoid,
                config.PLAYLIST_FETCH_LIMIT,
                CallbackQuery.from_user.id,
                True,
            )
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "spplay":
        try:
            result, _sp = await Spotify.playlist(videoid)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "spalbum":
        try:
            result, _sp = await Spotify.album(videoid)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "spartist":
        try:
            result, _sp = await Spotify.artist(videoid)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "apple":
        try:
            result, _ap = await Apple.playlist(videoid, True)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "saavn":
        try:
            result, _sv = await Saavn.playlist(videoid, config.PLAYLIST_FETCH_LIMIT)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    elif ptype == "sc":
        try:
            result, _sc = await SoundCloud.playlist(videoid, config.PLAYLIST_FETCH_LIMIT)
        except Exception:
            return await mystic.edit_text(_["play_3"])
    try:
        await stream(
            _,
            mystic,
            user_id,
            result,
            chat_id,
            user_name,
            CallbackQuery.message.chat.id,
            video,
            streamtype="playlist",
            spotify=spotify,
            forceplay=ffplay,
        )
    except Exception as e:
        ex_type = type(e).__name__
        err = e if ex_type == "AssistantErr" else _["general_2"].format(ex_type)
        return await mystic.edit_text(err)
    return await mystic.delete()


@app.on_callback_query(filters.regex("slider") & ~BANNED_USERS)
@languageCB
async def slider_queries(client, CallbackQuery, _):
    callback_data = CallbackQuery.data.strip()
    callback_request = callback_data.split(None, 1)[1]
    what, rtype, query, user_id, cplay, fplay = callback_request.split("|")
    if CallbackQuery.from_user.id != int(user_id):
        try:
            return await CallbackQuery.answer(_["playcb_1"], show_alert=True)
        except Exception:
            return
    what = str(what)
    rtype = int(rtype)
    if what == "F":
        query_type = 0 if rtype == 9 else int(rtype + 1)
    elif what == "B":
        query_type = 9 if rtype == 0 else int(rtype - 1)
    else:
        return
    try:
        await CallbackQuery.answer(_["playcb_2"])
    except Exception:
        pass
    title, duration_min, thumbnail, vidid = await YouTube.slider(query, query_type)
    buttons = slider_markup(_, vidid, user_id, query, query_type, cplay, fplay)
    med = InputMediaPhoto(
        media=thumbnail,
        caption=_["play_10"].format(title.title(), duration_min),
    )
    return await CallbackQuery.edit_message_media(
        media=med, reply_markup=InlineKeyboardMarkup(buttons)
    )
