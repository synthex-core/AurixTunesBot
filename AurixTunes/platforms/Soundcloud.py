import asyncio
import os
import re
from typing import Optional, Tuple

from yt_dlp import YoutubeDL

from AurixTunes.utils.formatters import seconds_to_min

DOWNLOAD_DIR = "downloads"


def _pick_direct_audio_url(info: dict) -> Optional[str]:
    direct = info.get("url")
    if direct and str(direct).startswith("http"):
        return direct
    for fmt in reversed(info.get("formats") or []):
        u = fmt.get("url")
        if u and str(u).startswith("http"):
            return u
    return None


class SoundAPI:
    def __init__(self):
        self.regex = r"(?:soundcloud\.com|on\.soundcloud\.com)"
        self.opts = {
            "outtmpl": os.path.join(DOWNLOAD_DIR, "sc_%(id)s.%(ext)s"),
            "format": "bestaudio[protocol=https][abr>=128]/bestaudio[protocol=https]/bestaudio[ext=opus]/bestaudio/best",
            "retries": 2,
            "nooverwrites": False,
            "continuedl": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "geo_bypass": True,
            "nocheckcertificate": True,
            "socket_timeout": 4,
        }

    async def valid(self, link: str) -> bool:
        return bool(link and re.search(self.regex, link, re.IGNORECASE))

    async def is_playlist(self, link: str) -> bool:
        return bool(link and "/sets/" in link.lower())

    async def search(self, query: str) -> Optional[Tuple[dict, str]]:
        if not query or not query.strip():
            return None

        def _run():
            opts = {
                "format": "bestaudio[protocol=https][abr>=128]/bestaudio[protocol=https]/bestaudio[ext=opus]/bestaudio/best",
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noplaylist": True,
                "geo_bypass": True,
                "nocheckcertificate": True,
                "socket_timeout": 4,
            }
            target = query if query.startswith("http") else f"scsearch1:{query}"
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
                if not info:
                    return None
                if "entries" in info and info["entries"]:
                    info = info["entries"][0]
                if not info:
                    return None
                sc_id = str(info.get("id") or "")
                duration_sec = int(info.get("duration") or 0)
                if 0 < duration_sec < 45:
                    return None
                duration_min = seconds_to_min(duration_sec) if duration_sec else "0:00"
                thumb = info.get("thumbnail") or ""
                if not thumb and info.get("thumbnails"):
                    thumb = info["thumbnails"][-1].get("url", "")
                return {
                    "id": sc_id,
                    "vidid": f"sc_{sc_id}" if sc_id else "soundcloud",
                    "title": info.get("title") or "SoundCloud Track",
                    "duration_sec": duration_sec,
                    "duration_min": duration_min,
                    "uploader": info.get("uploader") or "SoundCloud",
                    "thumb": thumb,
                    "link": info.get("webpage_url") or (query if query.startswith("http") else ""),
                    "stream_url": _pick_direct_audio_url(info),
                    "platform": "soundcloud",
                }

        try:
            details = await asyncio.get_event_loop().run_in_executor(None, _run)
            if details:
                return details, details["id"]
        except Exception as e:
            print(f"[SOUNDCLOUD SEARCH ERROR] {e}")
        return None

    async def playlist(self, url: str, limit: int = 25) -> Tuple[list, Optional[str]]:
        def _run():
            opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "extract_flat": True,
                "geo_bypass": True,
                "socket_timeout": 5,
            }
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    return [], None
                entries = info.get("entries") or []
                results = []
                for entry in entries[:limit]:
                    if not entry:
                        continue
                    title = entry.get("title") or entry.get("url") or entry.get("webpage_url")
                    if title:
                        results.append(title)
                return results, str(info.get("id") or url)

        try:
            return await asyncio.get_event_loop().run_in_executor(None, _run)
        except Exception as e:
            print(f"[SOUNDCLOUD PLAYLIST ERROR] {e}")
            return [], None

    async def download(self, url_or_query: str):
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        target = url_or_query if url_or_query.startswith("http") else f"scsearch1:{url_or_query}"

        def _run():
            with YoutubeDL(dict(self.opts)) as ydl:
                info = ydl.extract_info(target, download=True)
                if not info:
                    return None
                if "entries" in info and info["entries"]:
                    info = info["entries"][0]
                if not info:
                    return None
                done = info.get("requested_downloads") or []
                filepath = done[0].get("filepath") if done else ydl.prepare_filename(info)
                if not filepath or not os.path.exists(filepath):
                    return None
                duration_sec = int(info.get("duration") or 0)
                if 0 < duration_sec < 45:
                    return None
                duration_min = seconds_to_min(duration_sec) if duration_sec else "0:00"
                thumb = info.get("thumbnail") or ""
                if not thumb and info.get("thumbnails"):
                    thumb = info["thumbnails"][-1].get("url", "")
                return {
                    "id": str(info.get("id") or ""),
                    "vidid": "soundcloud",
                    "title": info.get("title") or "SoundCloud Track",
                    "duration_sec": duration_sec,
                    "duration_min": duration_min,
                    "uploader": info.get("uploader") or "SoundCloud",
                    "thumb": thumb,
                    "link": info.get("webpage_url") or url_or_query,
                    "filepath": filepath,
                    "stream_url": _pick_direct_audio_url(info),
                    "platform": "soundcloud",
                }, filepath

        try:
            res = await asyncio.get_event_loop().run_in_executor(None, _run)
            return res if res else False
        except Exception as e:
            print(f"[SOUNDCLOUD DOWNLOAD ERROR] {e}")
            return False
