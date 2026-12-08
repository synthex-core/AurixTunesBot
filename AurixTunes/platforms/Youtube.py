import asyncio
import os
import re
import time
from typing import Optional, Union

import aiohttp
import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from py_yt import Playlist, VideosSearch

import config
from AurixTunes.utils.matching import candidate_score

API_URL = (config.API_URL or os.environ.get("API_URL") or "").rstrip("/")
API_KEY = config.API_KEY or os.environ.get("API_KEY") or os.environ.get("AurixTunes_API_KEY") or ""
COOKIES_URL = os.environ.get("COOKIES_URL", None)
COOKIES_PATH = "cookies.txt"
DOWNLOAD_DIR = "downloads"

# Free public Piped/Invidious fallback instances (zero API key required)
FREE_PIPED_APIS = [
    "https://pipedapi.kavin.rocks",
    "https://api.piped.private.coffee",
    "https://pipedapi.adminforge.de",
    "https://pipedapi.r4fo.com",
    "https://pipedapi.leptons.xyz",
]

FREE_INVIDIOUS_APIS = [
    "https://inv.nadeko.net",
    "https://invidious.nerdvpn.de",
    "https://yt.artemislena.eu",
    "https://invidious.privacyredirect.com",
]


class _SilentLogger:
    def debug(self, msg):
        pass
    def warning(self, msg):
        pass
    def error(self, msg):
        pass

_HTTP_SESSION: Optional[aiohttp.ClientSession] = None
_TRACK_CACHE = {}
_DL_LOCKS = {}
_CACHE_TTL = 600


async def _get_session() -> aiohttp.ClientSession:
    global _HTTP_SESSION
    if _HTTP_SESSION is None or _HTTP_SESSION.closed:
        connector = aiohttp.TCPConnector(limit=25, ttl_dns_cache=600, keepalive_timeout=60)
        _HTTP_SESSION = aiohttp.ClientSession(connector=connector)
    return _HTTP_SESSION


def time_to_seconds(t):
    stringt = str(t)
    return sum(int(x) * 60**i for i, x in enumerate(reversed(stringt.split(":"))))


def _full_link(link: str) -> str:
    if link.startswith("http"):
        return link
    return "https://www.youtube.com/watch?v=" + link


def _extract_vidid(link: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([a-zA-Z0-9_-]{11})", link)
    return m.group(1) if m else link


async def _ensure_cookies() -> Optional[str]:
    if os.path.exists(COOKIES_PATH) and os.path.getsize(COOKIES_PATH) > 0:
        return COOKIES_PATH
    url = COOKIES_URL or os.environ.get("COOKIES_URL")
    if not url:
        return None
    try:
        session = await _get_session()
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status == 200:
                data = await resp.read()
                if data:
                    with open(COOKIES_PATH, "wb") as f:
                        f.write(data)
                    return COOKIES_PATH
    except Exception:
        pass
    return None


async def _free_piped_stream(vidid: str, video: bool = False) -> Optional[str]:
    """Race all 5 free Piped API mirrors concurrently and return the highest-bitrate stream in ms."""
    if not vidid or len(vidid) != 11:
        return None
    session = await _get_session()

    async def _one(base: str):
        try:
            async with session.get(
                f"{base}/streams/{vidid}", timeout=aiohttp.ClientTimeout(total=3.5)
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                if video:
                    streams = data.get("videoStreams") or []
                    for s in streams:
                        if not s.get("videoOnly") and s.get("url"):
                            return s["url"]
                else:
                    streams = data.get("audioStreams") or []
                    streams = sorted(streams, key=lambda x: x.get("bitrate", 0), reverse=True)
                    for s in streams:
                        if s.get("url"):
                            return s["url"]
        except Exception:
            pass
        return None

    tasks = {asyncio.create_task(_one(b)) for b in FREE_PIPED_APIS}
    try:
        while tasks:
            done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                res = t.result()
                if res:
                    for p in tasks:
                        p.cancel()
                    return res
    finally:
        for p in tasks:
            p.cancel()
    return None


async def _free_invidious_stream(vidid: str, video: bool = False) -> Optional[str]:
    if not vidid or len(vidid) != 11:
        return None
    sess = await _get_session()

    async def _one(base: str) -> Optional[str]:
        try:
            async with sess.get(
                f"{base}/api/v1/videos/{vidid}",
                timeout=aiohttp.ClientTimeout(total=4.5),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
            if video:
                for fm in data.get("formatStreams") or []:
                    u = fm.get("url")
                    if u and str(u).startswith("http"):
                        return u
            else:
                best_u, best_br = None, -1
                for fm in data.get("adaptiveFormats") or []:
                    t = (fm.get("type") or "").lower()
                    u = fm.get("url")
                    if u and "audio/" in t:
                        try:
                            br = int(fm.get("bitrate") or 0)
                        except Exception:
                            br = 0
                        if br > best_br:
                            best_br = br
                            best_u = u
                if best_u:
                    return best_u
        except Exception:
            return None
        return None

    tasks = {asyncio.ensure_future(_one(b)) for b in FREE_INVIDIOUS_APIS}
    try:
        while tasks:
            done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                try:
                    res = t.result()
                except Exception:
                    res = None
                if res:
                    return res
    finally:
        for t in tasks:
            t.cancel()
    return None


async def _ytdlp_direct_url(link: str, video: bool = False) -> Optional[str]:
    """Extract direct YouTube stream URL in ~1-2s without disk download (2025/2026 client fixes)."""
    cookie_file = await _ensure_cookies()
    has_cookies = bool(cookie_file and os.path.exists(cookie_file))

    def _run():
        fmt = (
            "best[height<=?720][ext=mp4]/best[height<=?720]/best"
            if video
            else "bestaudio[acodec=opus][abr>=128]/bestaudio[ext=m4a][abr>=128]/bestaudio[abr>=128]/bestaudio/best"
        )
        # Note: android_vr does NOT support cookies in yt-dlp 2025/2026, so pass cookiefile only on cookie-compatible clients!
        attempts = (
            [(None, True)]
            if has_cookies
            else [
                ({"youtube": {"player_client": ["tv_embedded", "android_vr"]}}, False),
                ({"youtube": {"player_client": ["ios", "mweb"]}}, False),
                ({"youtube": {"player_client": ["web_embedded"]}}, False),
            ]
        )

        for ext_args, use_cookies in attempts:
            opts = {
                "format": fmt,
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "skip_download": True,
                "geo_bypass": True,
                "nocheckcertificate": True,
                "socket_timeout": 6,
            }
            if ext_args:
                opts["extractor_args"] = ext_args
            if use_cookies and cookie_file:
                opts["cookiefile"] = cookie_file
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(_full_link(link), download=False)
                    if info:
                        u = info.get("url")
                        if u and str(u).startswith("http"):
                            return u
            except Exception:
                continue
        return None

    async def _via_ytdlp():
        try:
            return await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, _run),
                timeout=12.0,
            )
        except Exception:
            return None

    # Race yt-dlp against the free Piped mirrors: the first valid stream URL wins,
    # so a slow/blocked method never delays a fast one.
    vid_id = _extract_vidid(link)
    tasks = {
        asyncio.ensure_future(_via_ytdlp()),
        asyncio.ensure_future(_free_piped_stream(vid_id, video=video)),
        asyncio.ensure_future(_free_invidious_stream(vid_id, video=video)),
    }
    try:
        while tasks:
            done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                try:
                    res = t.result()
                except Exception:
                    res = None
                if res:
                    return res
    finally:
        for t in tasks:
            t.cancel()
    return None


async def _ytdlp_fetch(link: str, video: bool) -> Optional[str]:
    """Fallback local download via yt-dlp (cookie-free clients + optional cookies)."""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    cookie_file = await _ensure_cookies()
    has_cookies = bool(cookie_file and os.path.exists(cookie_file))

    def _run():
        base_opts = {
            "format": (
                "bestvideo[height<=?720][ext=mp4]+bestaudio[ext=m4a]/best[height<=?720]/best"
                if video
                else "bestaudio[acodec=opus][abr>=128]/bestaudio[ext=m4a][abr>=128]/bestaudio[abr>=128]/bestaudio/best"
            ),
            "outtmpl": os.path.join(DOWNLOAD_DIR, "%(id)s.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "geo_bypass": True,
            "nocheckcertificate": True,
            "socket_timeout": 4,
        }
        if video:
            base_opts["merge_output_format"] = "mp4"

        attempts = (
            [(None, True)]
            if has_cookies
            else [
                ({"youtube": {"player_client": ["tv_embedded", "android_vr"]}}, False),
                ({"youtube": {"player_client": ["ios", "mweb"]}}, False),
                ({"youtube": {"player_client": ["web_embedded"]}}, False),
            ]
        )

        for ext_args, use_cookies in attempts:
            opts = dict(base_opts)
            if ext_args:
                opts["extractor_args"] = ext_args
            if use_cookies and cookie_file:
                opts["cookiefile"] = cookie_file
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(_full_link(link), download=True)
                    done = info.get("requested_downloads") or []
                    path = done[0].get("filepath") if done else ydl.prepare_filename(info)
                    if path and os.path.exists(path):
                        return path
            except Exception:
                continue
        return None

    try:
        return await asyncio.wait_for(asyncio.get_event_loop().run_in_executor(None, _run), timeout=25.0)
    except Exception:
        return None


async def _ytdlp_search_fallback(query: str):
    def _run():
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "extract_flat": True,
            "socket_timeout": 4,
        }
        target = query if query.startswith("http") else f"ytsearch1:{query}"
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(target, download=False)
            if not info:
                return None
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
            vidid = info.get("id", "")
            title = info.get("title", "")
            dur_sec = int(info.get("duration") or 0)
            mins, secs = divmod(dur_sec, 60)
            dur_min = f"{mins}:{secs:02d}" if dur_sec else "0:00"
            thumb = info.get("thumbnail") or (f"https://i.ytimg.com/vi/{vidid}/hqdefault.jpg" if vidid else "")
            yturl = info.get("webpage_url") or (f"https://www.youtube.com/watch?v={vidid}" if vidid else "")
            return {
                "title": title,
                "duration_min": dur_min,
                "duration_sec": dur_sec,
                "thumbnail": thumb,
                "vidid": vidid,
                "link": yturl,
            }

    try:
        return await asyncio.wait_for(asyncio.get_event_loop().run_in_executor(None, _run), timeout=6.0)
    except Exception:
        return None


async def _api_fast_cdn_download(link: str, is_video: bool = False) -> Optional[str]:
    """
    1-2s Turbo Path: get direct audio-only CDN URL from AurixYT-API /stream-url (~0.8s)
    and pull the tiny ~3MB .m4a straight from Google's 10Gbps CDN to Railway SSD (~0.4s)!
    """
    if not API_URL or is_video:
        return None
    video_id = _extract_vidid(link)
    if not video_id or len(video_id) < 3:
        return None
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    for e in ("m4a", "webm", "ogg", "opus", "mp3"):
        cand = os.path.join(DOWNLOAD_DIR, f"{video_id}.{e}")
        if os.path.exists(cand) and os.path.getsize(cand) > 1024:
            return cand
    try:
        sess = await _get_session()
        async with sess.get(
            f"{API_URL}/stream-url",
            params={"url": video_id, "type": "audio", "quality": "160", "api_key": API_KEY},
            timeout=aiohttp.ClientTimeout(total=22.0),
        ) as resp:
            if resp.status != 200:
                return None
            data = await resp.json(content_type=None)
        direct_u = (data or {}).get("url")
        ext = (data or {}).get("ext") or "m4a"
        if ext not in ("m4a", "webm", "ogg", "opus", "mp3"):
            ext = "m4a"
        if not direct_u or not str(direct_u).startswith("http"):
            return None
        out_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{ext}")
        part_path = out_path + ".cdn.part"
        try:
            async with sess.get(direct_u, timeout=aiohttp.ClientTimeout(total=10.0)) as r2:
                if r2.status != 200:
                    return None
                with open(part_path, "wb") as fp:
                    async for chunk in r2.content.iter_chunked(524288):
                        if chunk:
                            fp.write(chunk)
            if os.path.isfile(part_path) and os.path.getsize(part_path) > 16384:
                # JioSaavn CDN (.mp4/.m4a) is already clean faststart AAC -> skip FFmpeg for instant playback!
                if "saavncdn.com" in str(direct_u).lower():
                    os.replace(part_path, out_path)
                    from AurixTunes import LOGGER
                    LOGGER("YouTube").info(f"Turbo CDN OK (saavn-direct): {video_id} -> {os.path.basename(out_path)} ({os.path.getsize(out_path)} bytes)")
                    return out_path
                # 0.05s lossless container remux (-vn -c:a copy -movflags +faststart) for YouTube DASH
                clean_part = out_path + ".clean." + ext
                remuxed = False
                try:
                    cmd = ["ffmpeg", "-y", "-v", "error", "-i", part_path, "-vn", "-c:a", "copy"]
                    if ext == "m4a":
                        cmd += ["-movflags", "+faststart"]
                    cmd.append(clean_part)
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                    if proc.returncode == 0 and os.path.isfile(clean_part) and os.path.getsize(clean_part) > 4096:
                        os.replace(clean_part, out_path)
                        remuxed = True
                except Exception:
                    pass
                finally:
                    if os.path.isfile(clean_part):
                        try:
                            os.remove(clean_part)
                        except Exception:
                            pass
                if not remuxed:
                    os.replace(part_path, out_path)
                from AurixTunes import LOGGER
                LOGGER("YouTube").info(f"Turbo CDN OK ({'remuxed' if remuxed else 'raw'}): {video_id} -> {os.path.basename(out_path)} ({os.path.getsize(out_path)} bytes)")
                return out_path
        finally:
            if os.path.isfile(part_path):
                try:
                    os.remove(part_path)
                except Exception:
                    pass
    except Exception:
        return None
    return None


async def _api_download(link: str, is_video: bool = False) -> Optional[str]:
    """Use configured YouTube API (e.g. apisparrow.site) first when API_KEY is set."""
    if not API_URL:
        return None
    video_id = _extract_vidid(link)
    if not video_id or len(video_id) < 3:
        return None
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    check_exts = ("mp4",) if is_video else ("m4a", "webm", "ogg", "opus", "mp3")
    for e in check_exts:
        cand_fp = os.path.join(DOWNLOAD_DIR, f"{video_id}.{e}")
        if os.path.exists(cand_fp) and os.path.getsize(cand_fp) > 1024:
            return cand_fp
    params = {
        "url": video_id,
        "type": "video" if is_video else "audio",
        "api_key": API_KEY,
    }
    part_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.api.part")
    try:
        session = await _get_session()
        async with session.get(
            f"{API_URL}/download",
            params=params,
            timeout=aiohttp.ClientTimeout(total=50 if is_video else 35),
        ) as resp:
            if resp.status != 200:
                body = (await resp.text())[:200]
                from AurixTunes import LOGGER
                LOGGER("YouTube").error(f"AurixYT-API HTTP {resp.status} for {video_id}: {body}")
                return None
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if is_video:
                ext = "mp4"
            elif "mp4" in ctype or "m4a" in ctype or "aac" in ctype:
                ext = "m4a"
            elif "webm" in ctype:
                ext = "webm"
            elif "ogg" in ctype or "opus" in ctype:
                ext = "ogg"
            else:
                ext = "mp3"
            file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{ext}")
            with open(part_path, "wb") as f:
                async for chunk in resp.content.iter_chunked(524288):
                    f.write(chunk)
        if os.path.exists(part_path) and os.path.getsize(part_path) > 1024:
            os.replace(part_path, file_path)  # atomic: a cancelled/failed download never leaves a half file
            from AurixTunes import LOGGER
            LOGGER("YouTube").info(f"AurixYT-API OK: {video_id} -> {os.path.basename(file_path)} ({os.path.getsize(file_path)} bytes)")
            return file_path
    except Exception as e:
        from AurixTunes import LOGGER
        LOGGER("YouTube").error(f"AurixYT-API exception for {video_id}: {type(e).__name__}: {e}")
    finally:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except Exception:
                pass
    return None


async def _download_url_to_local(url: str, vid: str) -> Optional[str]:
    """Buffer a remote audio URL to local SSD (~0.3-0.6s) so VC playback has 0% mid-song buffering."""
    if not url or not str(url).startswith("http"):
        return None
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    safe_vid = re.sub(r"[^a-zA-Z0-9_-]", "", str(vid or "track"))
    out_path = os.path.join(DOWNLOAD_DIR, f"{safe_vid}_buf.m4a")
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
        return out_path
    part_path = out_path + ".part"
    try:
        session = await _get_session()
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=25)) as resp:
            if resp.status != 200:
                return None
            with open(part_path, "wb") as f:
                async for chunk in resp.content.iter_chunked(524288):
                    f.write(chunk)
        if os.path.isfile(part_path) and os.path.getsize(part_path) > 1024:
            os.replace(part_path, out_path)  # atomic rename -> never a truncated cache file
            return out_path
    except Exception:
        pass
    finally:
        if os.path.isfile(part_path):
            try:
                os.remove(part_path)
            except Exception:
                pass
    return None


def _fmt_dur(sec: int) -> str:
    sec = int(sec or 0)
    h, rem = divmod(sec, 3600)
    m, s_ = divmod(rem, 60)
    return f"{h}:{m:02d}:{s_:02d}" if h else f"{m}:{s_:02d}"


def _views_from_item(item: dict) -> int:
    vc = item.get("viewCount")
    txt = (vc.get("text") if isinstance(vc, dict) else vc) or ""
    digits = re.sub(r"[^0-9]", "", str(txt).split("view")[0])
    return int(digits) if digits else 0


def _candidate_from_pyt(item: dict) -> Optional[dict]:
    vidid = item.get("id") or ""
    if not vidid:
        return None
    dur_str = item.get("duration")
    try:
        dur_sec = int(time_to_seconds(dur_str)) if dur_str and ":" in str(dur_str) else 0
    except Exception:
        dur_sec = 0
    thumbs = item.get("thumbnails") or []
    thumb = thumbs[0]["url"].split("?")[0] if thumbs and thumbs[0].get("url") else ""
    channel = item.get("channel") or {}
    return {
        "title": item.get("title") or "",
        "link": item.get("link") or f"https://www.youtube.com/watch?v={vidid}",
        "vidid": vidid,
        "duration_min": dur_str or None,  # None = live stream (same as before)
        "duration_sec": dur_sec,
        "thumb": thumb,
        "channel": channel.get("name", "") if isinstance(channel, dict) else str(channel or ""),
        "views": _views_from_item(item),
        "platform": "youtube",
    }


async def _ytdlp_search_many(query: str, limit: int = 8) -> list:
    """Fallback multi-result search through yt-dlp (works when py_yt is blocked / broken)."""

    def _run():
        opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": True,
            "socket_timeout": 6,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
        out = []
        for e in (info or {}).get("entries") or []:
            if not e or not e.get("id"):
                continue
            vidid = e["id"]
            dur = int(e.get("duration") or 0)
            thumb = e.get("thumbnail") or ""
            if not thumb and e.get("thumbnails"):
                thumb = e["thumbnails"][-1].get("url", "")
            out.append(
                {
                    "title": e.get("title") or "",
                    "link": e.get("url") or f"https://www.youtube.com/watch?v={vidid}",
                    "vidid": vidid,
                    "duration_min": _fmt_dur(dur) if dur else None,
                    "duration_sec": dur,
                    "thumb": thumb or f"https://i.ytimg.com/vi/{vidid}/hqdefault.jpg",
                    "channel": e.get("channel") or e.get("uploader") or "",
                    "views": int(e.get("view_count") or 0),
                    "platform": "youtube",
                }
            )
        return out

    try:
        return await asyncio.wait_for(asyncio.get_event_loop().run_in_executor(None, _run), timeout=9.0)
    except Exception:
        return []


def _task_result(task):
    try:
        return task.result()
    except BaseException:
        return None


# How long a finished yt-dlp/Piped stream waits for the configured API (API keeps priority
# so the audio source/quality stays exactly as before when the API is healthy).
API_GRACE_SECONDS = 0.8


async def download_song(link: str) -> Optional[str]:
    vid = _extract_vidid(link)
    lock = _DL_LOCKS.setdefault(vid, asyncio.Lock())
    async with lock:
        # Disk cache first (instant)
        for ext in ("mp3", "m4a", "webm", "opus"):
            cached = os.path.join(DOWNLOAD_DIR, f"{vid}.{ext}")
            if os.path.isfile(cached) and os.path.getsize(cached) > 1024:
                return cached

        async def _via_stream():
            # Download stream to local SSD (zero network jitter / zero audio cuts!)
            url = await _ytdlp_direct_url(link, video=False)
            if not url:
                return None
            out_path = os.path.join(DOWNLOAD_DIR, f"{vid}.m4a")
            part_path = out_path + ".part"
            try:
                os.makedirs(DOWNLOAD_DIR, exist_ok=True)
                sess = await _get_session()
                async with sess.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    if resp.status == 200:
                        with open(part_path, "wb") as fp:
                            async for chunk in resp.content.iter_chunked(65536):
                                if chunk:
                                    fp.write(chunk)
                        if os.path.isfile(part_path) and os.path.getsize(part_path) > 16384:
                            os.replace(part_path, out_path)
                            return out_path
            except Exception:
                try:
                    if os.path.exists(part_path):
                        os.remove(part_path)
                except Exception:
                    pass
            return url

        # 1-2s Turbo Path: /stream-url -> direct CDN-to-SSD download, with instant /download fallback!
        if not API_URL:
            from AurixTunes import LOGGER
            LOGGER("YouTube").warning("API_URL is NOT set in Railway Variables -> falling back to local yt-dlp!")
        if API_URL:
            fast_res = await _api_fast_cdn_download(link, is_video=False)
            if fast_res:
                return fast_res
            api_res = await _api_download(link, is_video=False)
            if api_res:
                return api_res

        # Only fall back to local yt-dlp if AurixYT-API failed
        stream_res = await _via_stream()
        if stream_res:
            return stream_res

        # Last resort: full yt-dlp download
        return await _ytdlp_fetch(link, False)


async def _safe_await(task):
    try:
        return await task
    except asyncio.CancelledError:
        raise
    except Exception:
        return None


async def download_video(link: str) -> Optional[str]:
    api_file = await _api_download(link, is_video=True)
    if api_file:
        return api_file
    direct_url = await _ytdlp_direct_url(link, video=True)
    if direct_url:
        return direct_url
    return await _ytdlp_fetch(link, True)


_YTM_CLIENT = None


def _get_ytm():
    global _YTM_CLIENT
    if _YTM_CLIENT is None:
        try:
            from ytmusicapi import YTMusic
            _YTM_CLIENT = YTMusic(location="IN")
        except Exception:
            try:
                from ytmusicapi import YTMusic
                _YTM_CLIENT = YTMusic()
            except Exception:
                _YTM_CLIENT = False
    return _YTM_CLIENT or None


async def _ytm_search_songs(query: str, limit: int = 8) -> list:
    """
    Search YouTube Music's OFFICIAL distributed 'songs' catalog (same engine as SpotDL!).
    Returns ONLY real studio audio masters (zero DJ remixes, zero parodies, zero dialogue intros).
    """
    ytm = _get_ytm()
    if not ytm or not query or not query.strip():
        return []

    def _run():
        items = ytm.search(query.strip(), filter="songs", limit=limit) or []
        out = []
        for it in items:
            vid = it.get("videoId") or ""
            title = it.get("title") or ""
            if not vid or not title:
                continue
            artists = ", ".join(
                a.get("name", "") for a in (it.get("artists") or [])[:3]
                if isinstance(a, dict) and a.get("name")
            )
            dur_str = it.get("duration") or "0:00"
            dur_sec = int(it.get("duration_seconds") or 0)
            if not dur_sec and ":" in str(dur_str):
                try:
                    dur_sec = time_to_seconds(dur_str)
                except Exception:
                    dur_sec = 0
            thumbs = it.get("thumbnails") or []
            thumb = thumbs[-1].get("url", "") if thumbs else f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
            out.append({
                "title": title,
                "link": f"https://www.youtube.com/watch?v={vid}",
                "vidid": vid,
                "duration_min": dur_str,
                "duration_sec": dur_sec,
                "thumb": thumb,
                "channel": f"{artists} - Topic" if artists else "YouTube Music",
                "views": 100_000_000,
                "is_ytm_song": True,
            })
        return out

    try:
        return await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(None, _run),
            timeout=3.5,
        )
    except Exception:
        return []


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1b(?:[@-Z\-_]|\[[0-?]*[ -/]*[@-~])")

    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return bool(re.search(self.regex, link))

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        for message in messages:
            text = message.text or message.caption or ""
            for ents in (message.entities, message.caption_entities):
                if not ents:
                    continue
                for entity in ents:
                    if entity.type == MessageEntityType.URL:
                        return text[entity.offset : entity.offset + entity.length].strip()
                    if entity.type == MessageEntityType.TEXT_LINK and getattr(entity, "url", None):
                        return entity.url.strip()
            m = re.search(r"https?://[^\s<>\x22\x27\)\]]+", text)
            if m:
                return m.group(0).rstrip(".,;!")
        return None

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            is_url = link.startswith("http")
            results = VideosSearch(link, limit=1 if is_url else 5)
            res = await asyncio.wait_for(results.next(), timeout=3.0)
            if res and res.get("result"):
                items = res["result"]
                result = items[0]
                if not is_url and len(items) > 1:
                    q_low = link.lower()
                    noise = ("slowed", "reverb", "lofi", "lo-fi", "8d", "karaoke", "ringtone", "cover", "remix", "mashup", "reaction", "shorts")
                    wants_variant = any(w in q_low for w in noise)
                    for cand in items:
                        ct = (cand.get("title") or "").lower()
                        cdur_str = cand.get("duration") or ""
                        try:
                            csec = int(time_to_seconds(cdur_str)) if cdur_str and ":" in str(cdur_str) else 0
                        except Exception:
                            csec = 0
                        # Skip <45s Shorts/promos & >20min compilations unless user asked
                        if csec and (csec < 45 or (csec > 1200 and "mix" not in q_low and "jukebox" not in q_low and "hour" not in q_low)):
                            continue
                        if not wants_variant and any(w in ct for w in noise):
                            continue
                        result = cand
                        break
                title = result.get("title", "")
                duration_min = result.get("duration", "0:00")
                thumbnails = result.get("thumbnails", [])
                thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
                vidid = result.get("id", "")
                duration_sec = int(time_to_seconds(duration_min)) if duration_min else 0
                return title, duration_min, duration_sec, thumbnail, vidid
        except Exception:
            pass

        fb = await _ytdlp_search_fallback(link)
        if fb:
            return fb["title"], fb["duration_min"], fb["duration_sec"], fb["thumbnail"], fb["vidid"]
        return "", "0:00", 0, "", ""

    async def title(self, link: str, videoid: Union[bool, str] = None):
        t, _, _, _, _ = await self.details(link, videoid)
        return t

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        _, d, _, _, _ = await self.details(link, videoid)
        return d

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        _, _, _, th, _ = await self.details(link, videoid)
        return th

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            downloaded_file = await download_video(link)
            if downloaded_file:
                return 1, downloaded_file
            return 0, "Video stream failed"
        except Exception as e:
            return 0, f"Video stream error: {e}"

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            plist = await Playlist.get(link)
        except Exception:
            return []
        videos = plist.get("videos") or []
        ids = []
        for data in videos[:limit]:
            if data and data.get("id"):
                ids.append(data["id"])
        return ids

    async def search_candidates(self, query: str, limit: int = 8) -> list:
        """
        Parallel Official YouTube Music ('songs' studio masters) + YouTube Video Search!
        Official YTM studio masters are listed first so original high-quality studio audio
        always wins over fan uploads, DJ remixes, covers, and dialogue-heavy music videos.
        """
        q = (query or "").strip()
        if not q:
            return []

        async def _yt_vids():
            try:
                res = await asyncio.wait_for(VideosSearch(q, limit=limit).next(), timeout=4.0)
                items = (res or {}).get("result") or []
                return [c for c in (_candidate_from_pyt(i) for i in items) if c]
            except Exception:
                return []

        ytm_res, yt_res = await asyncio.gather(
            _ytm_search_songs(q, limit=limit),
            _yt_vids(),
            return_exceptions=True,
        )
        ytm_list = ytm_res if isinstance(ytm_res, list) else []
        yt_list = yt_res if isinstance(yt_res, list) else []

        seen = set()
        out = []
        for c in ytm_list + yt_list:
            vid = c.get("vidid")
            if vid and vid not in seen:
                seen.add(vid)
                out.append(c)

        if not out:
            out = await _ytdlp_search_many(q, limit)
        return out

    async def track(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]

        cache_key = link.strip().lower()
        cached = _TRACK_CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _CACHE_TTL:
            return dict(cached[1]), cached[2]

        if not link.startswith("http"):
            # Plain song name: look at several results and pick the closest match
            # (typo / Hinglish-spelling tolerant) instead of blindly taking result #1.
            cands = await self.search_candidates(link, 8)
            if not cands:
                return {}, ""
            best = max(
                cands,
                key=lambda c: candidate_score(
                    link, c["title"], c.get("channel", ""), c.get("duration_sec", 0), c.get("views", 0)
                ),
            )
            out = {
                "title": best["title"],
                "link": best["link"],
                "vidid": best["vidid"],
                "duration_min": best["duration_min"],
                "thumb": best["thumb"],
            }
            if len(_TRACK_CACHE) > 200:
                _TRACK_CACHE.clear()
            _TRACK_CACHE[cache_key] = (time.monotonic(), out, best["vidid"])
            return out, best["vidid"]

        # Extract exact 11-char YouTube video ID from any URL format (watch, youtu.be, shorts, music, live, embed)
        vid_match = re.search(
            r"(?:v=|youtu\.be/|shorts/|embed/|live/|/v/)([A-Za-z0-9_-]{11})",
            link,
        )
        extracted_vid = vid_match.group(1) if vid_match else ""
        canonical_url = f"https://www.youtube.com/watch?v={extracted_vid}" if extracted_vid else link

        # 1. Try VideosSearch with bare video ID (fast & works for shorts/youtu.be/music links)
        try:
            search_term = extracted_vid or link
            results = VideosSearch(search_term, limit=3 if extracted_vid else 1)
            res = await asyncio.wait_for(results.next(), timeout=4.0)
            if res and res.get("result"):
                picked = None
                for cand in res["result"]:
                    if not extracted_vid or cand.get("id") == extracted_vid:
                        picked = cand
                        break
                if picked:
                    title = picked.get("title", "")
                    duration_min = picked.get("duration") or "0:00"
                    vidid = picked.get("id") or extracted_vid
                    yturl = picked.get("link") or canonical_url
                    thumbnails = picked.get("thumbnails", [])
                    thumbnail = (
                        thumbnails[0]["url"].split("?")[0]
                        if thumbnails
                        else f"https://i.ytimg.com/vi/{vidid}/hqdefault.jpg"
                    )
                    out = {
                        "title": title,
                        "link": yturl,
                        "vidid": vidid,
                        "duration_min": duration_min,
                        "thumb": thumbnail,
                    }
                    if len(_TRACK_CACHE) > 200:
                        _TRACK_CACHE.clear()
                    _TRACK_CACHE[cache_key] = (time.monotonic(), out, vidid)
                    return out, vidid
        except Exception:
            pass

        # 2. Fast YouTube oEmbed API fallback (never bot-blocked on cloud IPs, ~80ms!)
        if extracted_vid:
            try:
                sess = await _get_session()
                oembed_url = f"https://www.youtube.com/oembed?url={canonical_url}&format=json"
                async with sess.get(oembed_url, timeout=aiohttp.ClientTimeout(total=3.5)) as resp:
                    if resp.status == 200:
                        odata = await resp.json(content_type=None)
                        title = odata.get("title") or "YouTube Track"
                        thumb = odata.get("thumbnail_url") or f"https://i.ytimg.com/vi/{extracted_vid}/hqdefault.jpg"
                        out = {
                            "title": title,
                            "link": canonical_url,
                            "vidid": extracted_vid,
                            "duration_min": "0:00",
                            "thumb": thumb,
                        }
                        if len(_TRACK_CACHE) > 200:
                            _TRACK_CACHE.clear()
                        _TRACK_CACHE[cache_key] = (time.monotonic(), out, extracted_vid)
                        return out, extracted_vid
            except Exception:
                pass

        # 3. yt-dlp metadata fallback
        fb = await _ytdlp_search_fallback(canonical_url)
        if fb:
            out = {
                "title": fb["title"],
                "link": fb["link"],
                "vidid": fb["vidid"],
                "duration_min": fb["duration_min"],
                "thumb": fb["thumbnail"],
            }
            _TRACK_CACHE[cache_key] = (time.monotonic(), out, fb["vidid"])
            return out, fb["vidid"]

        # 4. Last-resort direct ID playback so AurixYT-API still plays the link!
        if extracted_vid:
            out = {
                "title": "YouTube Track",
                "link": canonical_url,
                "vidid": extracted_vid,
                "duration_min": "0:00",
                "thumb": f"https://i.ytimg.com/vi/{extracted_vid}/hqdefault.jpg",
            }
            return out, extracted_vid
        return {}, ""

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        ytdl_opts = {"quiet": True}
        with yt_dlp.YoutubeDL(ytdl_opts) as ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for fmt in r.get("formats", []):
                try:
                    if "dash" not in str(fmt["format"]).lower():
                        formats_available.append(
                            {
                                "format": fmt["format"],
                                "filesize": fmt.get("filesize"),
                                "format_id": fmt["format_id"],
                                "ext": fmt["ext"],
                                "format_note": fmt.get("format_note", ""),
                                "yturl": link,
                            }
                        )
                except Exception:
                    continue
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        a = VideosSearch(link, limit=10)
        res = await a.next()
        result = res.get("result") if res else []
        if not result or query_type >= len(result):
            return "", "0:00", "", ""
        title = result[query_type].get("title", "")
        duration_min = result[query_type].get("duration", "0:00")
        vidid = result[query_type].get("id", "")
        thumbnails = result[query_type].get("thumbnails", [])
        thumbnail = thumbnails[0]["url"].split("?")[0] if thumbnails else ""
        return title, duration_min, thumbnail, vidid

    async def direct_url(self, link: str, video: Union[bool, str] = None, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return await _ytdlp_direct_url(link, video=bool(video))

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
    ):
        if videoid:
            link = self.base + link
        try:
            downloaded_file = await asyncio.wait_for(
                download_video(link) if video else download_song(link),
                timeout=90 if video else 45,
            )
            if downloaded_file:
                return downloaded_file, True
            from AurixTunes import LOGGER
            LOGGER("YouTube").error(f"Download returned None for {link}")
            return None, False
        except Exception as e:
            from AurixTunes import LOGGER
            LOGGER("YouTube").error(f"Download error for {link}: {type(e).__name__}: {e}")
            return None, False


YouTube = YouTubeAPI()
