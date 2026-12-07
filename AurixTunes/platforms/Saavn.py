import asyncio
import html
import math
import os
import re
from typing import List, Optional, Tuple

import aiohttp

from AurixTunes.utils.formatters import seconds_to_min
from AurixTunes.utils.matching import candidate_score

DOWNLOAD_DIR = "downloads"

SAAVN_API_BASES = [
    "https://saavn.sumit.co/api",
    "https://saavn.dev/api",
    "https://jiosaavn-api-privatecvc2.vercel.app",
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

NOISE_TAGS = (
    "slowed",
    "reverb",
    "lofi",
    "lo-fi",
    "8d",
    "karaoke",
    "ringtone",
    "instrumental",
    "remix",
    "mashup",
    "cover",
    "sped up",
    "nightcore",
)

_SESSION: Optional[aiohttp.ClientSession] = None


async def _get_session() -> aiohttp.ClientSession:
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        connector = aiohttp.TCPConnector(limit=30, ttl_dns_cache=600, keepalive_timeout=60)
        _SESSION = aiohttp.ClientSession(connector=connector, headers=HEADERS)
    return _SESSION


def _clean_text(text: str) -> str:
    return html.unescape(str(text)).strip() if text else ""


def _tokens(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def score_track_match(query: str, title: str, duration_sec: int = 0, extra: str = "", popularity: int = 0) -> float:
    """
    Typo-tolerant match score (0.0 - ~1.1) between the user's query and a candidate track.
    Misspellings, Hinglish spelling variants and spacing mistakes are tolerated; slowed /
    lofi / remix / cover / karaoke / ringtone versions are pushed down unless requested.
    """
    return candidate_score(query, title, extra, duration_sec, popularity)


def _pick_best_url(items) -> Optional[str]:
    if not items:
        return None
    if isinstance(items, str):
        return items
    if isinstance(items, list):
        for q in ("320kbps", "160kbps", "96kbps"):
            for entry in items:
                if isinstance(entry, dict) and str(entry.get("quality", "")).lower() == q:
                    url = entry.get("url") or entry.get("link")
                    if url:
                        return url
        for entry in reversed(items):
            if isinstance(entry, dict):
                url = entry.get("url") or entry.get("link")
                if url:
                    return url
    return None


def _pick_best_image(items) -> str:
    if not items:
        return ""
    if isinstance(items, str):
        return items
    if isinstance(items, list):
        for q in ("500x500", "150x150"):
            for entry in items:
                if isinstance(entry, dict) and str(entry.get("quality", "")).lower() == q:
                    url = entry.get("url") or entry.get("link")
                    if url:
                        return url
        for entry in reversed(items):
            if isinstance(entry, dict):
                url = entry.get("url") or entry.get("link")
                if url:
                    return url
    return ""


def _parse_song(song: dict) -> Optional[dict]:
    if not isinstance(song, dict):
        return None
    dl_url = _pick_best_url(song.get("downloadUrl") or song.get("download_url"))
    if not dl_url:
        return None
    song_id = str(song.get("id") or "")
    title = _clean_text(song.get("name") or song.get("title") or "Unknown Track")
    artists = ""
    if isinstance(song.get("artists"), dict):
        primary = song["artists"].get("primary") or song["artists"].get("all") or []
        names = [_clean_text(a.get("name", "")) for a in primary if isinstance(a, dict) and a.get("name")]
        artists = ", ".join(names[:2])
    elif song.get("primaryArtists"):
        artists = _clean_text(song.get("primaryArtists"))
    full_title = f"{title} - {artists}" if artists and artists.lower() not in title.lower() else title
    try:
        duration_sec = int(float(song.get("duration") or 0))
    except Exception:
        duration_sec = 0
    duration_min = seconds_to_min(duration_sec) if duration_sec > 0 else "0:00"
    thumb = _pick_best_image(song.get("image"))
    link = song.get("url") or ""
    return {
        "id": song_id,
        "vidid": f"saavn_{song_id}" if song_id else "saavn",
        "title": full_title,
        "raw_title": title,
        "duration_sec": duration_sec,
        "duration_min": duration_min,
        "thumb": thumb,
        "link": link,
        "download_url": dl_url,
        "stream_url": dl_url,
        "uploader": artists or "JioSaavn",
        "play_count": int(song.get("playCount") or 0),
        "platform": "saavn",
    }


async def _fetch_one(session: aiohttp.ClientSession, url: str, params: dict = None) -> Optional[dict]:
    try:
        async with session.get(
            url, params=params, timeout=aiohttp.ClientTimeout(total=3.5)
        ) as resp:
            if resp.status == 200:
                data = await resp.json(content_type=None)
                if isinstance(data, dict) and (data.get("success") or data.get("data")):
                    return data
    except Exception:
        pass
    return None


async def _api_get_race(path: str, params: dict = None) -> Optional[dict]:
    session = await _get_session()
    tasks = {
        asyncio.create_task(_fetch_one(session, f"{base}{path}", params))
        for base in SAAVN_API_BASES
    }
    try:
        while tasks:
            done, tasks = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                res = t.result()
                if res:
                    for pending in tasks:
                        pending.cancel()
                    return res
    finally:
        for pending in tasks:
            pending.cancel()
    return None


class SaavnAPI:
    def __init__(self):
        self.regex = r"(?:jiosaavn\.com|saavn\.com)"

    async def valid(self, link: str) -> bool:
        return bool(link and re.search(self.regex, link, re.IGNORECASE))

    async def search_candidates(self, query: str, limit: int = 10) -> List[dict]:
        """Return up to `limit` parsed JioSaavn songs (unfiltered, in API order)."""
        if not query or not query.strip():
            return []
        data = await _api_get_race("/search/songs", params={"query": query.strip(), "limit": limit})
        if not data:
            return []
        results = (data.get("data") or {}).get("results") or []
        out = []
        for song in results:
            parsed = _parse_song(song)
            if parsed:
                out.append(parsed)
        return out

    @staticmethod
    def rank(query: str, candidates: List[dict]) -> List[Tuple[float, dict]]:
        ranked = []
        for c in candidates:
            sc = score_track_match(
                query,
                c.get("raw_title") or c.get("title", ""),
                c.get("duration_sec", 0),
                extra=c.get("uploader", ""),
                popularity=c.get("play_count", 0),
            )
            ranked.append((sc, c))
        ranked.sort(key=lambda x: x[0], reverse=True)
        return ranked

    async def search(self, query: str, min_score: float = 0.45) -> Optional[Tuple[dict, str]]:
        """Search JioSaavn and return the best (typo-tolerant) match."""
        ranked = self.rank(query, await self.search_candidates(query))
        if ranked and ranked[0][0] >= min_score:
            best = ranked[0][1]
            best["match_score"] = ranked[0][0]
            return best, best["id"]
        return None

    async def track(self, query_or_url: str) -> Optional[Tuple[dict, str]]:
        if await self.valid(query_or_url):
            data = await _api_get_race("/songs", params={"link": query_or_url})
            if data:
                songs = data.get("data")
                if isinstance(songs, list) and songs:
                    parsed = _parse_song(songs[0])
                    if parsed:
                        return parsed, parsed["id"]
                elif isinstance(songs, dict):
                    parsed = _parse_song(songs)
                    if parsed:
                        return parsed, parsed["id"]
            slug = query_or_url.rstrip("/").split("/")[-2] if "/song/" in query_or_url else ""
            if slug:
                return await self.search(slug.replace("-", " "), min_score=0.45)
            return None
        return await self.search(query_or_url)

    async def playlist(self, url: str, limit: int = 25) -> Tuple[list, Optional[str]]:
        if not await self.valid(url):
            return [], None
        endpoint = "/albums" if "/album/" in url else "/playlists"
        data = await _api_get_race(endpoint, params={"link": url, "limit": limit})
        if not data:
            return [], None
        payload = data.get("data") or {}
        songs = payload.get("songs") or []
        results = []
        for song in songs[:limit]:
            name = _clean_text(song.get("name") or song.get("title") or "")
            if not name:
                continue
            artists = ""
            if isinstance(song.get("artists"), dict):
                primary = song["artists"].get("primary") or []
                artists = " ".join(
                    _clean_text(a.get("name", "")) for a in primary[:2] if isinstance(a, dict)
                )
            elif song.get("primaryArtists"):
                artists = _clean_text(song.get("primaryArtists"))
            results.append(f"{name} {artists}".strip())
        plist_id = str(payload.get("id") or url)
        return results, plist_id

    async def download(self, track_details: dict) -> Optional[Tuple[dict, str]]:
        if not isinstance(track_details, dict):
            return None
        dl_url = track_details.get("download_url")
        if not dl_url:
            return None
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(track_details.get("id") or "track"))
        file_path = os.path.join(DOWNLOAD_DIR, f"saavn_{safe_id}.m4a")
        if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
            track_details["filepath"] = file_path
            return track_details, file_path
        try:
            session = await _get_session()
            async with session.get(dl_url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    return None
                with open(file_path, "wb") as f:
                    async for chunk in resp.content.iter_chunked(262144):
                        f.write(chunk)
            if os.path.exists(file_path) and os.path.getsize(file_path) > 0:
                track_details["filepath"] = file_path
                return track_details, file_path
        except Exception as e:
            print(f"[SAAVN DOWNLOAD ERROR] {e}")
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except Exception:
                    pass
        return None
