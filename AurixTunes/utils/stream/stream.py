import asyncio
import os
from random import randint
from typing import Union

from pyrogram.types import InlineKeyboardMarkup

import config
from AurixTunes import Carbon, Resolver, Saavn, SoundCloud, YouTube, app
from AurixTunes.core.call import Aurix, _prefetch_next
from AurixTunes.misc import db
from AurixTunes.utils.database import add_active_video_chat, is_active_chat
from AurixTunes.utils.exceptions import AssistantErr
from AurixTunes.utils.inline import aq_markup, close_markup, stream_markup
from AurixTunes.utils.pastebin import AurixBin
from AurixTunes.utils.stream.queue import put_queue, put_queue_index
from AurixTunes.utils.thumbnails import gen_thumb


async def _send_platform_now_playing(
    _,
    original_chat_id,
    chat_id,
    title,
    duration_min,
    user_name,
    thumb_url,
    link_url,
    fallback_photo,
):
    button = stream_markup(_, chat_id)
    photo = thumb_url if (thumb_url and str(thumb_url).startswith("http")) else fallback_photo
    link = link_url if (link_url and str(link_url).startswith("http")) else config.SUPPORT_GROUP
    try:
        return await app.send_photo(
            original_chat_id,
            photo=photo,
            caption=_["stream_1"].format(link, title[:23], duration_min, user_name),
            reply_markup=InlineKeyboardMarkup(button),
        )
    except Exception:
        return await app.send_photo(
            original_chat_id,
            photo=fallback_photo,
            caption=_["stream_1"].format(link, title[:23], duration_min, user_name),
            reply_markup=InlineKeyboardMarkup(button),
        )


async def stream(
    _,
    mystic,
    user_id,
    result,
    chat_id,
    user_name,
    original_chat_id,
    video: Union[bool, str] = None,
    streamtype: Union[bool, str] = None,
    spotify: Union[bool, str] = None,
    forceplay: Union[bool, str] = None,
):
    if not result:
        return
    if forceplay:
        await Aurix.force_stop_stream(chat_id)

    if streamtype == "playlist":
        msg = f"{_['play_19']}\n\n"
        count = 0
        position = 0
        for search in result:
            if int(count) == config.PLAYLIST_FETCH_LIMIT:
                continue
            if spotify and not video:
                try:
                    resolved = await Resolver.resolve_track(search, video=False)
                except Exception:
                    resolved = None
                if not resolved:
                    continue
                r_details, r_id, r_type = resolved
                title = (r_details.get("title") or "Unknown Track").title()
                duration_min = r_details.get("duration_min") or "0:00"
                duration_sec = int(r_details.get("duration_sec") or 0)
                if duration_sec > config.DURATION_LIMIT:
                    continue
                if r_type in ("saavn", "soundcloud"):
                    file_path = r_details.get("stream_url") or r_details.get("filepath")
                    if not file_path:
                        dl = await (
                            Saavn.download(r_details)
                            if r_type == "saavn"
                            else SoundCloud.download(r_details.get("link") or search)
                        )
                        if not dl:
                            continue
                        file_path = dl[1]
                    if await is_active_chat(chat_id):
                        await put_queue(
                            chat_id,
                            original_chat_id,
                            file_path,
                            title,
                            duration_min,
                            user_name,
                            r_type,
                            user_id,
                            "audio",
                        )
                        position = len(db.get(chat_id)) - 1
                        count += 1
                        msg += f"{count}. {title[:70]}\n"
                        msg += f"{_['play_20']} {position}\n\n"
                    else:
                        if not forceplay:
                            db[chat_id] = []
                        await Aurix.join_call(chat_id, original_chat_id, file_path, video=None)
                        await put_queue(
                            chat_id,
                            original_chat_id,
                            file_path,
                            title,
                            duration_min,
                            user_name,
                            r_type,
                            user_id,
                            "audio",
                            forceplay=forceplay,
                        )
                        run = await _send_platform_now_playing(
                            _,
                            original_chat_id,
                            chat_id,
                            title,
                            duration_min,
                            user_name,
                            r_details.get("thumb"),
                            r_details.get("link"),
                            config.SOUNCLOUD_IMG_URL,
                        )
                        db[chat_id][0]["mystic"] = run
                        db[chat_id][0]["markup"] = "tg"
                    continue
                vidid = r_id
                thumbnail = r_details.get("thumb", "")
            else:
                try:
                    (
                        title,
                        duration_min,
                        duration_sec,
                        thumbnail,
                        vidid,
                    ) = await YouTube.details(search, False if spotify else True)
                except Exception:
                    continue
                if str(duration_min) == "None" or not vidid:
                    continue
                if duration_sec > config.DURATION_LIMIT:
                    continue

            if await is_active_chat(chat_id):
                await put_queue(
                    chat_id,
                    original_chat_id,
                    f"vid_{vidid}",
                    title,
                    duration_min,
                    user_name,
                    vidid,
                    user_id,
                    "video" if video else "audio",
                )
                position = len(db.get(chat_id)) - 1
                count += 1
                msg += f"{count}. {title[:70]}\n"
                msg += f"{_['play_20']} {position}\n\n"
            else:
                if not forceplay:
                    db[chat_id] = []
                status = True if video else None
                try:
                    file_path, direct = await YouTube.download(
                        vidid, mystic, video=status, videoid=True
                    )
                except Exception:
                    file_path, direct = None, False
                if not file_path and not video:
                    fb = await Resolver.fallback_download_audio(result.get("orig_query") or title, yt_title=title, exclude=["youtube"])
                    if fb:
                        fb_details, file_path, fb_plat = fb
                        await Aurix.join_call(chat_id, original_chat_id, file_path, video=None)
                        await put_queue(
                            chat_id,
                            original_chat_id,
                            file_path,
                            fb_details.get("title", title),
                            fb_details.get("duration_min", duration_min),
                            user_name,
                            fb_plat,
                            user_id,
                            "audio",
                            forceplay=forceplay,
                        )
                        run = await _send_platform_now_playing(
                            _,
                            original_chat_id,
                            chat_id,
                            fb_details.get("title", title),
                            fb_details.get("duration_min", duration_min),
                            user_name,
                            fb_details.get("thumb"),
                            fb_details.get("link"),
                            config.SOUNCLOUD_IMG_URL,
                        )
                        db[chat_id][0]["mystic"] = run
                        db[chat_id][0]["markup"] = "tg"
                        continue
                if not file_path:
                    raise AssistantErr(_["play_14"])
                await Aurix.join_call(
                    chat_id,
                    original_chat_id,
                    file_path,
                    video=status,
                    image=thumbnail,
                )
                await put_queue(
                    chat_id,
                    original_chat_id,
                    file_path if direct else f"vid_{vidid}",
                    title,
                    duration_min,
                    user_name,
                    vidid,
                    user_id,
                    "video" if video else "audio",
                    forceplay=forceplay,
                )
                img = await _thumb_task
                button = stream_markup(_, chat_id)
                run = await app.send_photo(
                    original_chat_id,
                    photo=img,
                    caption=_["stream_1"].format(
                        f"https://t.me/{app.username}?start=info_{vidid}",
                        title[:23],
                        duration_min,
                        user_name,
                    ),
                    reply_markup=InlineKeyboardMarkup(button),
                )
                db[chat_id][0]["mystic"] = run
                db[chat_id][0]["markup"] = "stream"
        if count == 0:
            return
        link = await AurixBin(msg)
        lines = msg.count("\n")
        car = os.linesep.join(msg.split(os.linesep)[:17]) if lines >= 17 else msg
        carbon = await Carbon.generate(car, randint(100, 10000000))
        upl = close_markup(_)
        return await app.send_photo(
            original_chat_id,
            photo=carbon,
            caption=_["play_21"].format(position, link),
            reply_markup=upl,
        )

    elif streamtype == "youtube":
        vidid = result["vidid"]
        title = (result["title"]).title()
        duration_min = result["duration_min"]
        thumbnail = result["thumb"]
        status = True if video else None

        current_queue = db.get(chat_id)
        if current_queue is not None and len(current_queue) >= 20:
            return await app.send_message(
                original_chat_id,
                "» ʏᴏᴜ ᴄᴀɴ'ᴛ ᴀᴅᴅ ᴍᴏʀᴇ ᴛʜᴀɴ 20 sᴏɴɢs ᴛᴏ ᴛʜᴇ ǫᴜᴇᴜᴇ.",
            )

        # Pre-generate thumbnail in parallel with download so Pillow NEVER spikes CPU during VC audio!
        _thumb_task = asyncio.create_task(gen_thumb(vidid))
        try:
            file_path, direct = await YouTube.download(
                vidid, mystic, videoid=True, video=status
            )
        except Exception as e:
            from AurixTunes import LOGGER
            LOGGER("Stream").error(f"YouTube.download exception for {vidid} ({title}): {type(e).__name__}: {e}")
            file_path, direct = None, False

        if not file_path and not video:
            # YouTube could not be downloaded (blocked server IP / slow) -> play the SAME
            # song from JioSaavn / SoundCloud instead of failing with "Failed to fetch".
            fb = await Resolver.fallback_download_audio(
                result.get("orig_query") or title, yt_title=title, exclude=["youtube"]
            )
            if fb:
                fb_details, fb_path, fb_plat = fb
                result["matched_via"] = "JioSaavn" if fb_plat == "saavn" else fb_plat.title()
                fb_details = dict(fb_details)
                if not fb_details.get("filepath"):
                    fb_details["filepath"] = fb_path
                return await stream(
                    _,
                    mystic,
                    user_id,
                    fb_details,
                    chat_id,
                    user_name,
                    original_chat_id,
                    video=None,
                    streamtype=fb_plat,
                    forceplay=forceplay,
                )

        if not file_path:
            from AurixTunes import LOGGER
            LOGGER("Stream").error(f"play_14 raised (Failed to fetch track details) for vidid={vidid} title={title!r}")
            raise AssistantErr(_["play_14"])

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                file_path if direct else f"vid_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            if position == 1:
                asyncio.create_task(_prefetch_next(chat_id))
            button = aq_markup(_, chat_id)
            await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
        else:
            if not forceplay:
                db[chat_id] = []
            thumb_task = asyncio.create_task(gen_thumb(vidid))
            try:
                await Aurix.join_call(
                    chat_id,
                    original_chat_id,
                    file_path,
                    video=status,
                    image=thumbnail,
                )
            except Exception:
                thumb_task.cancel()
                raise
            await put_queue(
                chat_id,
                original_chat_id,
                file_path if direct else f"vid_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if video else "audio",
                forceplay=forceplay,
            )
            img = await thumb_task
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=img,
                caption=_["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{vidid}",
                    title[:23],
                    duration_min,
                    user_name,
                ),
                reply_markup=InlineKeyboardMarkup(button),
            )
            db[chat_id][0]["mystic"] = run
            db[chat_id][0]["markup"] = "stream"

    elif streamtype in ("saavn", "soundcloud"):
        current_queue = db.get(chat_id)
        if current_queue is not None and len(current_queue) >= 20:
            return await app.send_message(
                original_chat_id,
                "» ʏᴏᴜ ᴄᴀɴ'ᴛ ᴀᴅᴅ ᴍᴏʀᴇ ᴛʜᴀɴ 20 sᴏɴɢs ᴛᴏ ᴛʜᴇ ǫᴜᴇᴜᴇ.",
            )

        # Prefer local SSD file (zero network stutter/cuts); fallback to stream_url only if download fails
        file_path = result.get("filepath")
        if not file_path or not os.path.isfile(str(file_path)):
            file_path = None
            if streamtype == "saavn":
                dl = await Saavn.download(result)
                if dl:
                    result, file_path = dl
            else:
                dl = await SoundCloud.download(result.get("link") or result.get("title", ""))
                if dl:
                    result, file_path = dl
        if not file_path:
            file_path = result.get("stream_url")

        if not file_path:
            fb = await Resolver.fallback_download_audio(
                result.get("title", ""), exclude=[streamtype]
            )
            if fb:
                fb_details, fb_path, fb_plat = fb
                if fb_plat == "youtube":
                    return await stream(
                        _,
                        mystic,
                        user_id,
                        fb_details,
                        chat_id,
                        user_name,
                        original_chat_id,
                        video=None,
                        streamtype="youtube",
                        forceplay=forceplay,
                    )
                result = fb_details
                file_path = fb_path
                streamtype = fb_plat

        if not file_path:
            raise AssistantErr(_["play_14"])

        title = (result.get("title") or "Unknown Track").title()
        duration_min = result.get("duration_min") or "0:00"
        thumb_url = result.get("thumb") or ""
        link_url = result.get("link") or config.SUPPORT_GROUP

        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "audio",
            )
            position = len(db.get(chat_id)) - 1
            if position == 1:
                asyncio.create_task(_prefetch_next(chat_id))
            button = aq_markup(_, chat_id)
            await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
        else:
            if not forceplay:
                db[chat_id] = []
            await Aurix.join_call(chat_id, original_chat_id, file_path, video=None)
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "audio",
                forceplay=forceplay,
            )
            run = await _send_platform_now_playing(
                _,
                original_chat_id,
                chat_id,
                title,
                duration_min,
                user_name,
                thumb_url,
                link_url,
                config.SOUNCLOUD_IMG_URL,
            )
            db[chat_id][0]["mystic"] = run
            db[chat_id][0]["markup"] = "tg"

    elif streamtype == "telegram":
        file_path = result["path"]
        link = result["link"]
        title = (result["title"]).title()
        duration_min = result["dur"]
        status = True if video else None
        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "video" if video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            if position == 1:
                asyncio.create_task(_prefetch_next(chat_id))
            button = aq_markup(_, chat_id)
            await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
        else:
            if not forceplay:
                db[chat_id] = []
            await Aurix.join_call(chat_id, original_chat_id, file_path, video=status)
            await put_queue(
                chat_id,
                original_chat_id,
                file_path,
                title,
                duration_min,
                user_name,
                streamtype,
                user_id,
                "video" if video else "audio",
                forceplay=forceplay,
            )
            if video:
                await add_active_video_chat(chat_id)
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=config.TELEGRAM_VIDEO_URL if video else config.TELEGRAM_AUDIO_URL,
                caption=_["stream_1"].format(link, title[:23], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            db[chat_id][0]["mystic"] = run
            db[chat_id][0]["markup"] = "tg"

    elif streamtype == "live":
        link = result["link"]
        vidid = result["vidid"]
        title = (result["title"]).title()
        thumbnail = result["thumb"]
        duration_min = "Live Track"
        status = True if video else None
        if await is_active_chat(chat_id):
            await put_queue(
                chat_id,
                original_chat_id,
                f"live_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            if position == 1:
                asyncio.create_task(_prefetch_next(chat_id))
            button = aq_markup(_, chat_id)
            await app.send_message(
                chat_id=original_chat_id,
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
        else:
            if not forceplay:
                db[chat_id] = []
            n, file_path = await YouTube.video(link)
            if n == 0:
                raise AssistantErr(_["str_3"])
            await Aurix.join_call(
                chat_id,
                original_chat_id,
                file_path,
                video=status,
                image=thumbnail if thumbnail else None,
            )
            await put_queue(
                chat_id,
                original_chat_id,
                f"live_{vidid}",
                title,
                duration_min,
                user_name,
                vidid,
                user_id,
                "video" if video else "audio",
                forceplay=forceplay,
            )
            img = await gen_thumb(vidid)
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=img,
                caption=_["stream_1"].format(
                    f"https://t.me/{app.username}?start=info_{vidid}",
                    title[:23],
                    duration_min,
                    user_name,
                ),
                reply_markup=InlineKeyboardMarkup(button),
            )
            db[chat_id][0]["mystic"] = run
            db[chat_id][0]["markup"] = "tg"

    elif streamtype == "index":
        link = result
        title = "ɪɴᴅᴇx ᴏʀ ᴍ3ᴜ8 ʟɪɴᴋ"
        duration_min = "00:00"
        if await is_active_chat(chat_id):
            await put_queue_index(
                chat_id,
                original_chat_id,
                "index_url",
                title,
                duration_min,
                user_name,
                link,
                "video" if video else "audio",
            )
            position = len(db.get(chat_id)) - 1
            button = aq_markup(_, chat_id)
            await mystic.edit_text(
                text=_["queue_4"].format(position, title[:27], duration_min, user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
        else:
            if not forceplay:
                db[chat_id] = []
            await Aurix.join_call(
                chat_id,
                original_chat_id,
                link,
                video=True if video else None,
            )
            await put_queue_index(
                chat_id,
                original_chat_id,
                "index_url",
                title,
                duration_min,
                user_name,
                link,
                "video" if video else "audio",
                forceplay=forceplay,
            )
            button = stream_markup(_, chat_id)
            run = await app.send_photo(
                original_chat_id,
                photo=config.STREAM_IMG_URL,
                caption=_["stream_2"].format(user_name),
                reply_markup=InlineKeyboardMarkup(button),
            )
            db[chat_id][0]["mystic"] = run
            db[chat_id][0]["markup"] = "tg"
            await mystic.delete()
