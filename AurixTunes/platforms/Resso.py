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
}


class RessoAPI:
    def __init__(self):
        self.regex = r"^(https?:\/\/(?:m\.|www\.)?resso\.com\/)(.*)$"
        self.base = "https://m.resso.com/"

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
        title = None
        des = ""
        thumb = None
        for tag in soup.find_all("meta"):
            prop = tag.get("property") or tag.get("name")
            if prop == "og:title" and not title:
                title = tag.get("content")
            elif prop == "og:description" and not des:
                des = (tag.get("content") or "").split("·")[0].strip()
            elif prop == "og:image" and not thumb:
                thumb = tag.get("content")

        if not title and soup.title and soup.title.string:
            title = soup.title.string.strip()
        if not title:
            return False

        query = f"{title} {des}".strip() if des and des.lower() not in title.lower() else title.strip()
        from AurixTunes.platforms.Resolver import Resolver

        resolved = await Resolver.resolve_track(query, video=video, preferred_thumb=thumb)
        if not resolved:
            return False
        details, track_id, streamtype = resolved
        details["streamtype"] = streamtype
        return details, track_id
