import re
from typing import Union

import aiohttp
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def _clean_apple_title(raw: str) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"\s*[-–|]\s*Apple Music\s*$", "", raw, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+by\s+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*[-–]\s*Song\s*", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*[-–]\s*Single\s*", " ", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


class AppleAPI:
    def __init__(self):
        self.regex = r"^(https?:\/\/music\.apple\.com\/)(.*)$"
        self.base = "https://music.apple.com/in/playlist/"

    async def valid(self, link: str) -> bool:
        return bool(link and re.search(self.regex, link))

    async def track(self, url, playid: Union[bool, str] = None, video: bool = False):
        if playid:
            url = self.base + url
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    if response.status != 200:
                        return False
                    html = await response.text()
        except Exception:
            return False

        soup = BeautifulSoup(html, "html.parser")
        search = None
        thumb = None
        for tag in soup.find_all("meta"):
            prop = tag.get("property") or tag.get("name")
            if prop == "og:title" and not search:
                search = tag.get("content")
            elif prop == "og:image" and not thumb:
                thumb = tag.get("content")
        if not search and soup.title and soup.title.string:
            search = soup.title.string
        if not search:
            return False

        from AurixTunes.platforms.Resolver import Resolver

        resolved = await Resolver.resolve_track(
            _clean_apple_title(search), video=video, preferred_thumb=thumb
        )
        if not resolved:
            return False
        details, track_id, streamtype = resolved
        details["streamtype"] = streamtype
        return details, track_id

    async def playlist(self, url, playid: Union[bool, str] = None):
        if playid:
            url = self.base + url
        playlist_id = url.split("playlist/")[1] if "playlist/" in url else url
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=12)) as response:
                    if response.status != 200:
                        return [], playlist_id
                    html = await response.text()
        except Exception:
            return [], playlist_id

        soup = BeautifulSoup(html, "html.parser")
        results = []
        for item in soup.find_all("meta", attrs={"property": "music:song"}):
            content = item.get("content", "")
            m = re.search(r"/(?:album|song)/([^/]+)/", content)
            if m:
                results.append(m.group(1).replace("-", " ").strip())
        return results, playlist_id
