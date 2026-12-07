import asyncio
import json
import re
from typing import Optional, Tuple

import aiohttp
from bs4 import BeautifulSoup
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

import config

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def _extract_spotify_id(url: str) -> Tuple[Optional[str], Optional[str]]:
    m = re.search(r"open\.spotify\.com/(?:intl-[a-z-]+/)?(track|playlist|album|artist)/([a-zA-Z0-9]+)", url)
    if m:
        return m.group(1), m.group(2)
    return None, None


async def _fetch_embed_next_data(kind: str, item_id: str) -> Optional[dict]:
    embed_url = f"https://open.spotify.com/embed/{kind}/{item_id}"
    try:
        async with aiohttp.ClientSession(headers=HEADERS) as session:
            async with session.get(embed_url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return None
                html_text = await resp.text()
        soup = BeautifulSoup(html_text, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if script and script.string:
            return json.loads(script.string)
    except Exception:
        pass
    return None


async def _fetch_oembed_title(url: str) -> Tuple[Optional[str], Optional[str]]:
    try:
        async with aiohttp.ClientSession(headers=HEADERS) as session:
            async with session.get(
                "https://open.spotify.com/oembed",
                params={"url": url},
                timeout=aiohttp.ClientTimeout(total=8),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    return data.get("title"), data.get("thumbnail_url")
    except Exception:
        pass
    return None, None


class SpotifyAPI:
    def __init__(self):
        self.regex = r"^(https?:\/\/(?:open\.spotify\.com|spotify\.link|spoti\.fi)\/)(.*)$"
        self.client_id = config.SPOTIFY_CLIENT_ID
        self.client_secret = config.SPOTIFY_CLIENT_SECRET
        self._spotipy_blocked = False
        self._cat = None
        self._cat_lock = None
        if config.SPOTIFY_CLIENT_ID and config.SPOTIFY_CLIENT_SECRET:
            try:
                self.client_credentials_manager = SpotifyClientCredentials(
                    self.client_id, self.client_secret
                )
                self.spotify = spotipy.Spotify(
                    client_credentials_manager=self.client_credentials_manager
                )
            except Exception:
                self.spotify = None
        else:
            self.spotify = None

    async def valid(self, link: str) -> bool:
        return bool(link and re.search(self.regex, link))

    async def resolve_short_url(self, link: str) -> str:
        if not link or "open.spotify.com" in link:
            return link
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                async with session.get(link, allow_redirects=True, timeout=aiohttp.ClientTimeout(total=6)) as resp:
                    return str(resp.url)
        except Exception:
            return link

    def _pick_best_candidate(
        self, query: str, candidates: list, min_cov: float = 0.60, min_rel: float = 0.60
    ) -> Optional[Tuple[str, str]]:
        """
        Rank normalized (track_name, artist_list, thumb, popularity) candidates
        using our Devanagari-aware matching engine and strict coverage gate.
        """
        if not candidates:
            return None
        from AurixTunes.utils.matching import text_score, words, _coverage

        q_low = query.lower()
        q_toks = words(query, strip_filler=True)
        noise = (
            "slowed", "reverb", "lofi", "lo-fi", "karaoke", "cover",
            "remix", "unplugged", "reprise", "instrumental", "parody", "spoof",
        )
        wants_var = any(w in q_low for w in noise)

        best_item = None
        best_total = -999.0
        best_rel = 0.0
        best_cov = 0.0
        for idx, item in enumerate(candidates):
            tname, artists, thumb, pop_raw = item[0], item[1], item[2], item[3]
            sp_url = item[4] if len(item) > 4 else ""
            if not tname:
                continue
            clean_artists = [
                a for a in (artists or [])
                if a and "Various Artists" not in a
            ]
            artist_str = " ".join(clean_artists[:3])
            hay = words(tname, strip_filler=True) + words(artist_str, strip_filler=True)
            cov = _coverage(q_toks, hay) if q_toks else 0.0
            rel = text_score(query, tname, artist_str)
            pop = (int(pop_raw or 0) / 100.0) if pop_raw else max(0.0, (10 - idx) * 0.01)
            total = rel + 0.15 * pop
            name_low = tname.lower()
            if not wants_var and any(w in name_low for w in noise):
                total -= 0.45
            if total > best_total:
                best_total = total
                best_rel = rel
                best_cov = cov
                best_item = (tname, clean_artists[:2], thumb or "", sp_url)

        if not best_item or best_cov < min_cov or best_rel < min_rel:
            return None
        tname, artists, thumb, sp_url = best_item
        canonical = f"{tname} {' '.join(artists)}".strip()
        return canonical, thumb, sp_url

    async def _get_catalogue(self):
        """Lazy persistent SpotAPI Catalogue session (discovers web-player queries ONCE, then ~150ms/search)."""
        if self._cat is not None:
            return self._cat
        if self._cat_lock is None:
            self._cat_lock = asyncio.Lock()
        async with self._cat_lock:
            if self._cat is not None:
                return self._cat
            try:
                from spotapi import Catalogue
                cat = Catalogue()
                await cat.__aenter__()
                self._cat = cat
                return self._cat
            except Exception:
                return None

    async def warmup(self):
        """Pre-initialize SpotAPI web-player session on bot boot so first /play is instant."""
        try:
            await asyncio.wait_for(self._search_spotapi("o mere khuda", timeout=15.0), timeout=16.0)
        except Exception:
            pass

    async def _search_spotapi(self, query: str, timeout: float = 8.0) -> list:
        """Layer 1: Real Spotify Public Web Player search via SpotAPI (no API key / no Premium 403)."""
        try:
            from spotapi import Public
        except Exception:
            return []

        async def _do_search():
            cat = await self._get_catalogue()
            if cat is not None:
                try:
                    return await cat.search(query.strip(), types="track", limit=10)
                except TypeError:
                    return await cat.search(query.strip(), limit=10)
                except Exception:
                    # Reset stale session & fall back to one-shot Public.search
                    self._cat = None
            try:
                return await Public.search(query.strip(), types="track", limit=10)
            except TypeError:
                return await Public.search(query.strip(), limit=10)

        try:
            results = await asyncio.wait_for(_do_search(), timeout=timeout)
            def _as_list(obj):
                if obj is None:
                    return []
                if isinstance(obj, (list, tuple)):
                    return list(obj)
                if isinstance(obj, dict):
                    return list(obj.get("items") or [])
                items_attr = getattr(obj, "items", None)
                if items_attr is not None and not callable(items_attr):
                    return list(items_attr)
                try:
                    return list(obj)
                except TypeError:
                    return [obj]

            tracks_raw = getattr(results, "tracks", None) or (results.get("tracks") if isinstance(results, dict) else None)
            tracks = _as_list(tracks_raw)
            out = []
            for tr in tracks[:10]:
                tname = getattr(tr, "name", None) or (tr.get("name") if isinstance(tr, dict) else "") or ""
                raw_artists = getattr(tr, "artists", None) or (tr.get("artists") if isinstance(tr, dict) else None)
                artists = []
                for a in _as_list(raw_artists)[:3]:
                    if isinstance(a, str):
                        artists.append(a)
                    elif isinstance(a, dict):
                        artists.append(a.get("name") or "")
                    else:
                        artists.append(getattr(a, "name", "") or "")
                thumb = ""
                alb = getattr(tr, "album", None) or (tr.get("album") if isinstance(tr, dict) else None)
                if alb is not None:
                    imgs_raw = getattr(alb, "images", None) or (alb.get("images") if isinstance(alb, dict) else None)
                    imgs = _as_list(imgs_raw)
                    if imgs:
                        first = imgs[0]
                        thumb = first.get("url", "") if isinstance(first, dict) else (getattr(first, "url", "") or "")
                uri = getattr(tr, "uri", None) or (tr.get("uri") if isinstance(tr, dict) else "") or ""
                tid = uri.split(":")[-1] if "spotify:track:" in str(uri) else (getattr(tr, "id", None) or (tr.get("id") if isinstance(tr, dict) else "") or "")
                sp_url = f"https://open.spotify.com/track/{tid}" if tid else ""
                if tname:
                    out.append((tname, [a for a in artists if a], thumb, 0, sp_url))
            return out
        except Exception as e:
            try:
                from AurixTunes import LOGGER
                import traceback; LOGGER("Spotify").error(f"SpotAPI error ({type(e).__name__}: {e})\n{traceback.format_exc()}")
            except Exception:
                pass
            return []

    async def _search_spotipy(self, query: str) -> list:
        """Layer 2: Official Spotify Web API (auto-disabled if account hits 403 Premium-required)."""
        if not self.spotify or self._spotipy_blocked:
            return []

        def _run():
            res = self.spotify.search(q=query.strip(), type="track", limit=10, market="IN")
            items = (res or {}).get("tracks", {}).get("items") or []
            out = []
            for it in items:
                tname = it.get("name") or ""
                artists = [
                    a.get("name", "")
                    for a in (it.get("artists") or [])[:3]
                    if isinstance(a, dict) and a.get("name")
                ]
                imgs = (it.get("album") or {}).get("images") or []
                thumb = imgs[0].get("url") if imgs else ""
                pop = it.get("popularity") or 0
                sp_url = (it.get("external_urls") or {}).get("spotify") or (f"https://open.spotify.com/track/{it.get('id')}" if it.get("id") else "")
                out.append((tname, artists, thumb, pop, sp_url))
            return out

        try:
            return await asyncio.wait_for(
                asyncio.get_event_loop().run_in_executor(None, _run),
                timeout=2.5,
            )
        except Exception as e:
            err_s = str(e).lower()
            if "403" in err_s or "premium" in err_s:
                self._spotipy_blocked = True
            return []

    async def _search_deezer(self, query: str) -> list:
        """Layer 2: 100% Free Zero-Key Deezer Public Music API (~100ms, no Premium, no 403)."""
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                async with session.get(
                    "https://api.deezer.com/search",
                    params={"q": query.strip(), "limit": 10},
                    timeout=aiohttp.ClientTimeout(total=3.0),
                ) as resp:
                    if resp.status != 200:
                        return []
                    data = await resp.json(content_type=None)
            out = []
            for it in (data or {}).get("data") or []:
                tname = it.get("title") or ""
                artist = (it.get("artist") or {}).get("name") or ""
                thumb = (it.get("album") or {}).get("cover_big") or (it.get("album") or {}).get("cover_medium") or ""
                link = it.get("link") or ""
                if tname:
                    out.append((tname, [artist] if artist else [], thumb, 0, link))
            return out
        except Exception as e:
            from AurixTunes import LOGGER
            LOGGER("Spotify").error(f"Deezer API error ({type(e).__name__}: {e})")
            return []

    async def _search_itunes_in(self, query: str) -> list:
        """Layer 3: Official India Studio Music Catalog (iTunes Search API, zero auth, ~120ms, never 403s)."""
        try:
            async with aiohttp.ClientSession(headers=HEADERS) as session:
                async with session.get(
                    "https://itunes.apple.com/search",
                    params={
                        "term": query.strip(),
                        "country": "IN",
                        "media": "music",
                        "entity": "song",
                        "limit": 10,
                    },
                    timeout=aiohttp.ClientTimeout(total=3.0),
                ) as resp:
                    if resp.status != 200:
                        return []
                    data = await resp.json(content_type=None)
            out = []
            for it in (data or {}).get("results") or []:
                tname = it.get("trackName") or ""
                artist = it.get("artistName") or ""
                thumb = (it.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
                out.append((tname, [artist] if artist else [], thumb, 0))
            return out
        except Exception as e:
            from AurixTunes import LOGGER
            LOGGER("Spotify").error(f"iTunes catalog error ({type(e).__name__}: {e})")
            return []

    async def search_track(self, query: str, relaxed: bool = False) -> Optional[Tuple[str, str]]:
        """
        100% Pure Real Spotify Resolver (ZERO Apple Music / ZERO Deezer):
        1. SpotAPI (Open-Source Real Spotify Public Web Player — Free, NO Premium)
        2. Official Spotify Web API (only if Premium active & not 403-blocked)
        Returns None cleanly if not found on Spotify so Resolver obeys /platforms (YouTube/JioSaavn/SoundCloud).
        """
        if not query or not query.strip():
            return None

        from AurixTunes import LOGGER
        from AurixTunes.utils.matching import strip_filler_query

        clean_q = strip_filler_query(query) or query.strip()
        min_cov = 0.68
        min_rel = 0.68

        # Layer 1: SpotAPI (Open-Source Real Spotify Web Player — NO Premium needed!)
        cands1 = await self._search_spotapi(clean_q, timeout=7.5)
        picked1 = self._pick_best_candidate(clean_q, cands1, min_cov=min_cov, min_rel=min_rel)
        if picked1:
            LOGGER("Spotify").info(f"[SpotAPI] Matched: {picked1[0]} | {picked1[2]}")
            return (*picked1, "Spotify")

        # Layer 2: Official Spotify Web API (skipped automatically if 403 Premium-required)
        cands2 = await self._search_spotipy(clean_q)
        picked2 = self._pick_best_candidate(clean_q, cands2, min_cov=min_cov, min_rel=min_rel)
        if picked2:
            LOGGER("Spotify").info(f"[Spotify API] Matched: {picked2[0]} | {picked2[2]}")
            return (*picked2, "Spotify")

        LOGGER("Spotify").info(f"[Spotify] No exact match for {clean_q!r} -> falling back to enabled /platforms")
        return None

    async def track_query(self, link: str) -> Tuple[Optional[str], Optional[str]]:
        link = await self.resolve_short_url(link)
        kind, item_id = _extract_spotify_id(link)
        if self.spotify and not self._spotipy_blocked:
            try:
                target = item_id if (kind == "track" and item_id) else link.split("?")[0]
                track = await asyncio.get_event_loop().run_in_executor(
                    None, self.spotify.track, target
                )
                info = track["name"]
                for artist in track.get("artists", []):
                    fetched = f' {artist["name"]}'
                    if "Various Artists" not in fetched:
                        info += fetched
                imgs = (track.get("album") or {}).get("images") or []
                thumb = imgs[0].get("url") if imgs else None
                return info.strip(), thumb
            except Exception:
                pass

        kind, item_id = _extract_spotify_id(link)
        if kind == "track" and item_id:
            data = await _fetch_embed_next_data("track", item_id)
            if data:
                entity = (
                    data.get("props", {})
                    .get("pageProps", {})
                    .get("state", {})
                    .get("data", {})
                    .get("entity", {})
                )
                name = entity.get("name") or entity.get("title")
                artists = entity.get("artists") or []
                artist_str = " ".join(
                    a.get("name", "") for a in artists[:2] if isinstance(a, dict) and a.get("name")
                )
                visual = (entity.get("visualIdentity") or {}).get("image") or []
                thumb = visual[0].get("url") if visual else None
                if name:
                    return f"{name} {artist_str}".strip(), thumb

        title, thumb = await _fetch_oembed_title(link)
        if title:
            return title.strip(), thumb
        return None, None

    async def track(self, link: str, video: bool = False):
        query, thumb = await self.track_query(link)
        if not query:
            return False
        from AurixTunes.platforms.Resolver import Resolver

        resolved = await Resolver.resolve_track(query, video=video, preferred_thumb=thumb)
        if not resolved:
            return False
        details, track_id, streamtype = resolved
        details["streamtype"] = streamtype
        details["matched_via"] = "Spotify"
        return details, track_id

    async def _embed_tracklist(self, kind: str, item_id: str):
        data = await _fetch_embed_next_data(kind, item_id)
        if not data:
            return [], None
        entity = (
            data.get("props", {})
            .get("pageProps", {})
            .get("state", {})
            .get("data", {})
            .get("entity", {})
        )
        results = []
        for item in entity.get("trackList") or []:
            title = item.get("title") or item.get("name") or ""
            subtitle = item.get("subtitle") or ""
            if title:
                results.append(f"{title} {subtitle}".strip() if subtitle else title)
        return results, item_id

    async def playlist(self, url: str):
        if self.spotify:
            try:
                playlist = await asyncio.get_event_loop().run_in_executor(
                    None, self.spotify.playlist, url
                )
                results = []
                for item in playlist["tracks"]["items"]:
                    music_track = item.get("track")
                    if not music_track:
                        continue
                    info = music_track["name"]
                    for artist in music_track.get("artists", []):
                        fetched = f' {artist["name"]}'
                        if "Various Artists" not in fetched:
                            info += fetched
                    results.append(info)
                if results:
                    return results, playlist["id"]
            except Exception:
                pass
        _, item_id = _extract_spotify_id(url)
        return await self._embed_tracklist("playlist", item_id or url)

    async def album(self, url: str):
        if self.spotify:
            try:
                album = await asyncio.get_event_loop().run_in_executor(
                    None, self.spotify.album, url
                )
                results = []
                for item in album["tracks"]["items"]:
                    info = item["name"]
                    for artist in item.get("artists", []):
                        fetched = f' {artist["name"]}'
                        if "Various Artists" not in fetched:
                            info += fetched
                    results.append(info)
                if results:
                    return results, album["id"]
            except Exception:
                pass
        _, item_id = _extract_spotify_id(url)
        return await self._embed_tracklist("album", item_id or url)

    async def artist(self, url: str):
        if self.spotify:
            try:
                artistinfo = await asyncio.get_event_loop().run_in_executor(
                    None, self.spotify.artist, url
                )
                artisttoptracks = await asyncio.get_event_loop().run_in_executor(
                    None, self.spotify.artist_top_tracks, url
                )
                results = []
                for item in artisttoptracks.get("tracks", []):
                    info = item["name"]
                    for artist in item.get("artists", []):
                        fetched = f' {artist["name"]}'
                        if "Various Artists" not in fetched:
                            info += fetched
                    results.append(info)
                if results:
                    return results, artistinfo["id"]
            except Exception:
                pass
        _, item_id = _extract_spotify_id(url)
        return await self._embed_tracklist("artist", item_id or url)
