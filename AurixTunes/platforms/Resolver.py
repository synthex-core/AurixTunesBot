import asyncio
import os
import re
import time
from typing import List, Optional, Tuple

import aiohttp
import yt_dlp

from AurixTunes.platforms.Saavn import score_track_match
from AurixTunes.utils.formatters import seconds_to_min
from AurixTunes.utils.matching import candidate_score, normalize_key, strip_filler_query

DOWNLOAD_DIR = "downloads"

# ---- resolver tuning --------------------------------------------------------
_RESOLVE_CACHE = {}
_RESOLVE_TTL = 600          # remember resolved songs for 10 min (repeat plays are instant)
SEARCH_DEADLINE = 3.2       # max seconds to wait for the search sources
CONFIDENT_SCORE = 0.90      # this exact? stop waiting for the slower source
CONFIDENT_GRACE = 0.15       # ...but give it this long to finish first
ACCEPT_SCORE = 0.72         # below this, also try the spelling-corrected query
YT_TIE_BONUS = 0.02         # tie -> YouTube (same behaviour as before)
SUGGEST_URL = "https://suggestqueries.google.com/complete/search"

GENERIC_MEDIA_REGEX = re.compile(
    r"(?:bandcamp\.com|mixcloud\.com|audiomack\.com|vimeo\.com|dailymotion\.com|twitch\.tv|facebook\.com|fb\.watch|instagram\.com|tiktok\.com|twitter\.com|x\.com|reddit\.com)",
    re.IGNORECASE,
)


def _clean_yt_title_for_fallback(title: str) -> str:
    """Strip YouTube noise like (Official Video), [4K], | T-Series so fallback search finds the exact song."""
    if not title:
        return ""
    cleaned = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", title)
    cleaned = re.split(r"\||//|–|—", cleaned)[0]
    cleaned = re.sub(
        r"\b(official|video|audio|lyric|lyrics|full song|hd|4k|8k|mv|ft\.?|feat\.?)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def _merge(lists, key: str) -> list:
    """Merge candidate lists, dropping duplicates (by `key`) but keeping order."""
    seen, out = set(), []
    for lst in lists:
        for c in lst or []:
            k = c.get(key)
            if k and k not in seen:
                seen.add(k)
                out.append(c)
    return out


def _rank(refs, yt: list, sv: list):
    """
    Score every YouTube / JioSaavn candidate against every reference text
    (the user's query + spelling-corrected versions) and sort best-first.
    refs: [(text, weight), ...]
    """
    ranked = []
    for idx, c in enumerate(yt):
        sc = max(
            w * candidate_score(
                r, c.get("title", ""), c.get("channel", ""), c.get("duration_sec", 0), c.get("views", 0)
            )
            for r, w in refs
        )
        rank_bonus = (0.07 if idx == 0 else 0.04 if idx == 1 else 0.02 if idx == 2 else 0.0) if sc >= 0.45 else 0.0
        ytm_bonus = 0.16 if (c.get("is_ytm_song") and sc >= 0.55) else 0.0
        ranked.append((sc + YT_TIE_BONUS + rank_bonus + ytm_bonus, "youtube", c))
    for c in sv:
        sc = max(
            w * candidate_score(
                r,
                c.get("raw_title") or c.get("title", ""),
                c.get("uploader", ""),
                c.get("duration_sec", 0),
                c.get("play_count", 0),
            )
            for r, w in refs
        )
        ranked.append((sc, "saavn", c))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked


async def _spelling_suggestions(query: str) -> List[str]:
    """YouTube autocomplete = a free, fast 'did you mean' for misspelled song names."""
    try:
        from AurixTunes.platforms.Youtube import _get_session

        session = await _get_session()
        async with session.get(
            SUGGEST_URL,
            params={"client": "firefox", "ds": "yt", "gl": "IN", "hl": "en", "q": query},
            timeout=aiohttp.ClientTimeout(total=1.5),
        ) as resp:
            if resp.status != 200:
                return []
            data = await resp.json(content_type=None)
        sugg = data[1] if isinstance(data, list) and len(data) > 1 else []
        return [str(x) for x in sugg if x][:3]
    except Exception:
        return []


class MultiResolver:
    async def _search_all(self, q: str, refs, use_yt: bool, use_sv: bool):
        """Search YouTube + JioSaavn at the same time; return as soon as we are confident."""
        from AurixTunes import Saavn, YouTube

        jobs = {}
        if use_yt:
            jobs[asyncio.ensure_future(YouTube.search_candidates(q, 8))] = "yt"
            if "song" not in q.lower() and "audio" not in q.lower():
                jobs[asyncio.ensure_future(YouTube.search_candidates(f"{q} original song", 6))] = "yt2"
        if use_sv:
            jobs[asyncio.ensure_future(Saavn.search_candidates(q, 10))] = "sv"
        yt, sv = [], []
        pending = set(jobs)
        t0 = time.monotonic()
        confident_at = None
        try:
            while pending:
                remaining = SEARCH_DEADLINE - (time.monotonic() - t0)
                if confident_at is not None:
                    remaining = min(remaining, CONFIDENT_GRACE - (time.monotonic() - confident_at))
                if remaining <= 0:
                    break
                done, pending = await asyncio.wait(
                    pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
                )
                if not done:
                    break
                for t in done:
                    try:
                        res = t.result() or []
                    except Exception:
                        res = []
                    if jobs[t] in ("yt", "yt2"):
                        yt = _merge([yt, res], "vidid")
                    else:
                        sv = res
                if confident_at is None and pending:
                    ranked = _rank(refs, yt, sv)
                    if ranked and ranked[0][0] >= CONFIDENT_SCORE:
                        confident_at = time.monotonic()
        finally:
            for t in pending:
                t.cancel()
        return yt, sv

    async def resolve_track(
        self,
        query: str,
        video: bool = False,
        preferred_thumb: Optional[str] = None,
        exclude: Optional[List[str]] = None,
    ) -> Optional[Tuple[dict, str, str]]:
        """
        Find the song the user MEANT, even with spelling mistakes.

        1. YouTube + JioSaavn are searched in parallel (not one after another).
        2. Every result is scored with a typo/Hinglish-tolerant matcher; slowed/lofi/
           remix/cover/shorts/compilations lose unless the user asked for them.
        3. If the best score is still weak, YouTube's own "did you mean" suggestion
           (and the query without filler words) is searched too and merged in.
        4. The best candidate is always returned, so a wrong name still plays the
           closest song instead of failing.
        Returns (details, track_id, "youtube" | "saavn") or None when nothing was found.
        """
        q = (query or "").strip()
        if not q:
            return None
        from AurixTunes.utils.database import get_platform_states
        pstates = await get_platform_states()
        sp_on = pstates.get("spotify", True)
        yt_on = pstates.get("youtube", False)
        sv_on = pstates.get("saavn", False)

        excluded = set(exclude or [])
        if not yt_on and not sp_on:
            use_yt = False
        else:
            use_yt = "youtube" not in excluded
        use_sv = False  # Saavn runs ONLY as fallback if enabled & primary fails
        if not (sp_on or yt_on or sv_on):
            return None

        p_sig = (sp_on, yt_on, sv_on)
        key = (normalize_key(q), bool(video), tuple(sorted(excluded)), p_sig)
        hit = _RESOLVE_CACHE.get(key)
        if hit and (time.monotonic() - hit[0]) < _RESOLVE_TTL:
            details, ident, plat = hit[1]
            return dict(details), ident, plat

        from AurixTunes import Spotify, YouTube

        refs = [(q, 1.0)]
        sugg_task = asyncio.ensure_future(_spelling_suggestions(q))
        sp_task = None
        yt, sv = [], []
        try:
            # STEP 1: Run Spotify (SpotAPI) + India-localized YouTube Music/Search cleanly!
            # When BOTH are ON, race them in parallel so Indian trending hits (location="IN")
            # are never hijacked by US/EU un-localized SpotAPI tracks (e.g. Russian "Арзуу" or random kids tracks).
            sp_res = None
            used_spotify = False
            sp_url = ""
            sp_source = "Spotify"

            if sp_on and not video and yt_on and ("youtube" not in excluded):
                sp_fut = asyncio.ensure_future(
                    asyncio.wait_for(Spotify.search_track(q, relaxed=False), timeout=4.5)
                )
                yt_fut = asyncio.ensure_future(self._search_all(q, refs, True, False))
                sp_out, yt_out = await asyncio.gather(sp_fut, yt_fut, return_exceptions=True)
                if isinstance(yt_out, tuple):
                    yt, sv = yt_out
                if isinstance(sp_out, tuple) and sp_out and sp_out[0]:
                    sp_res = sp_out
                    canonical_q = sp_res[0]
                    sp_thumb = sp_res[1] if len(sp_res) > 1 else ""
                    sp_url = sp_res[2] if len(sp_res) > 2 else ""
                    sp_source = sp_res[3] if len(sp_res) > 3 else "Spotify"
                    # Skip slow 2nd YouTube search if India YTM already has a high-confidence studio match (>= 0.88)!
                    _pre_ranked = _rank([(q, 1.05), (canonical_q, 0.98)], yt, [])
                    if not _pre_ranked or _pre_ranked[0][0] < 0.88:
                        yt_sp, _ = await self._search_all(canonical_q, [(canonical_q, 1.0), (q, 1.0)], True, False)
                        yt = _merge([yt, yt_sp], "vidid")
                    # Weight user's original query higher (1.05) + Spotify canonical (0.98) so real IN hits win!
                    refs = [(q, 1.05), (canonical_q, 0.98)]
                    used_spotify = True
                    if not preferred_thumb and sp_thumb:
                        preferred_thumb = sp_thumb
            elif sp_on and not video:
                try:
                    sp_res = await asyncio.wait_for(
                        Spotify.search_track(q, relaxed=False),
                        timeout=8.0,
                    )
                except Exception:
                    sp_res = None
                if sp_res and sp_res[0]:
                    used_spotify = True
                    canonical_q = sp_res[0]
                    sp_thumb = sp_res[1] if len(sp_res) > 1 else ""
                    sp_url = sp_res[2] if len(sp_res) > 2 else ""
                    sp_source = sp_res[3] if len(sp_res) > 3 else "Spotify"
                    refs = [(canonical_q, 1.05), (q, 0.95)]
                    if not preferred_thumb and sp_thumb:
                        preferred_thumb = sp_thumb
                    yt, sv = await self._search_all(canonical_q, refs, True, False)
            elif (yt_on or video) and ("youtube" not in excluded):
                yt, sv = await self._search_all(q, refs, True, False)

            ranked = _rank(refs, yt, sv)

            if (yt_on or video) and (not ranked or ranked[0][0] < ACCEPT_SCORE):
                try:
                    sugg = await asyncio.wait_for(asyncio.shield(sugg_task), timeout=1.5)
                except Exception:
                    sugg = []
                seen = {normalize_key(q)}
                extra_queries = []
                for cand_q in list(sugg[:2]) + [strip_filler_query(q)]:
                    k = normalize_key(cand_q)
                    if cand_q and k and k not in seen:
                        seen.add(k)
                        extra_queries.append(cand_q)
                extra_queries = extra_queries[:2]
                for eq in extra_queries:
                    refs.append((eq, 0.97))
                if extra_queries:
                    rounds = await asyncio.gather(
                        *[self._search_all(eq, refs, use_yt, use_sv) for eq in extra_queries],
                        return_exceptions=True,
                    )
                    rounds = [r for r in rounds if isinstance(r, tuple)]
                    yt = _merge([yt] + [r[0] for r in rounds], "vidid")
                    sv = _merge([sv] + [r[1] for r in rounds], "id")
                    ranked = _rank(refs, yt, sv)
        finally:
            if not sugg_task.done():
                sugg_task.cancel()
            if sp_task is not None and not sp_task.done():
                sp_task.cancel()

        if not ranked and sv_on and (not video) and ("saavn" not in excluded):
            # Primary failed or timed out & JioSaavn is ON -> fallback to JioSaavn!
            _, sv_fb = await self._search_all(q, refs, use_yt=False, use_sv=True)
            ranked = _rank(refs, [], sv_fb)
        if not ranked:
            from AurixTunes import LOGGER
            LOGGER("Resolver").error(f"No match found for query={q!r} | platforms={pstates} | used_spotify={used_spotify}")
            return None

        score, plat, cand = ranked[0]
        details = dict(cand)
        if preferred_thumb and not details.get("thumb"):
            details["thumb"] = preferred_thumb
        details["platform"] = plat
        details["matched_via"] = sp_source if (used_spotify and plat == "youtube") else ("JioSaavn" if plat == "saavn" else plat.title())
        if sp_url:
            details["spotify_url"] = sp_url
            details["link"] = sp_url
        details["match_score"] = round(score, 3)
        ident = details.get("vidid") if plat == "youtube" else details.get("id")
        if not ident:
            return None

        if len(_RESOLVE_CACHE) > 300:
            _RESOLVE_CACHE.clear()
        _RESOLVE_CACHE[key] = (time.monotonic(), (dict(details), ident, plat))
        return details, ident, plat

    async def fallback_download_audio(
        self, query: str, yt_title: str = "", exclude: Optional[List[str]] = None
    ) -> Optional[Tuple[dict, str, str]]:
        """
        Used when the main source cannot be downloaded (e.g. YouTube blocks the server IP).
        Searches JioSaavn with BOTH the cleaned matched title and the user's own text,
        ranks with the fuzzy matcher and tries the 3 best results; then SoundCloud; then YouTube.
        Returns (details, file_path_or_url, platform) or None.
        """
        from AurixTunes import Saavn, SoundCloud, YouTube
        from AurixTunes.utils.database import get_platform_states

        pstates = await get_platform_states()
        excluded = set(exclude or [])
        if not pstates.get("saavn", False):
            excluded.add("saavn")
        if not pstates.get("soundcloud", False):
            excluded.add("soundcloud")
        if not pstates.get("youtube", False):
            excluded.add("youtube")
        refs: List[str] = []
        for r in (_clean_yt_title_for_fallback(yt_title), (query or "").strip()):
            if r and normalize_key(r) not in {normalize_key(x) for x in refs}:
                refs.append(r)
        if not refs:
            return None

        # 1. JioSaavn (fast, no IP block)
        if "saavn" not in excluded:
            try:
                lists = await asyncio.gather(
                    *[asyncio.wait_for(Saavn.search_candidates(r, 10), timeout=6.0) for r in refs],
                    return_exceptions=True,
                )
                cands = _merge([x for x in lists if isinstance(x, list)], "id")
                scored = []
                for c in cands:
                    sc = max(
                        score_track_match(
                            r,
                            c.get("raw_title") or c.get("title", ""),
                            c.get("duration_sec", 0),
                            extra=c.get("uploader", ""),
                            popularity=c.get("play_count", 0),
                        )
                        for r in refs
                    )
                    scored.append((sc, c))
                scored.sort(key=lambda x: x[0], reverse=True)
                for sc, c in scored[:3]:
                    if sc < 0.30:
                        break
                    try:
                        dl = await asyncio.wait_for(Saavn.download(c), timeout=25.0)
                    except Exception:
                        dl = None
                    if dl:
                        return dl[0], dl[1], "saavn"
                    if c.get("stream_url"):
                        return c, c["stream_url"], "saavn"
            except Exception:
                pass

        # 2. SoundCloud
        if "soundcloud" not in excluded:
            for q in refs:
                try:
                    dl = await asyncio.wait_for(SoundCloud.download(q), timeout=20.0)
                    if dl:
                        return dl[0], dl[1], "soundcloud"
                except Exception:
                    continue

        # 3. YouTube (only when it was not the source that just failed)
        if "youtube" not in excluded:
            for q in refs:
                try:
                    details, vidid = await asyncio.wait_for(YouTube.track(q), timeout=8.0)
                    if details and vidid:
                        fpath, _ = await YouTube.download(vidid, None, videoid=True, video=False)
                        if fpath:
                            details["filepath"] = fpath
                            return details, fpath, "youtube"
                except Exception:
                    continue

        return None

    async def is_generic_media_url(self, url: str) -> bool:
        return bool(url and GENERIC_MEDIA_REGEX.search(url))

    async def download_generic_url(self, url: str, video: bool = False) -> Optional[Tuple[dict, str]]:
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)

        def _run():
            opts = {
                "outtmpl": os.path.join(DOWNLOAD_DIR, "ext_%(id)s.%(ext)s"),
                "format": (
                    "bestvideo[height<=?720]+bestaudio/best[height<=?720]/best"
                    if video
                    else "bestaudio/best"
                ),
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "geo_bypass": True,
                "nocheckcertificate": True,
                "retries": 2,
                "socket_timeout": 5,
            }
            if video:
                opts["merge_output_format"] = "mp4"
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    return None
                if "entries" in info and info["entries"]:
                    info = info["entries"][0]
                done = info.get("requested_downloads") or []
                filepath = done[0].get("filepath") if done else ydl.prepare_filename(info)
                if not filepath or not os.path.exists(filepath):
                    return None
                duration_sec = int(info.get("duration") or 0)
                duration_min = seconds_to_min(duration_sec) if duration_sec else "0:00"
                return {
                    "id": str(info.get("id") or "ext"),
                    "vidid": "soundcloud",
                    "title": info.get("title") or "External Media",
                    "duration_sec": duration_sec,
                    "duration_min": duration_min,
                    "uploader": info.get("uploader") or info.get("extractor_key") or "Web",
                    "thumb": info.get("thumbnail") or "",
                    "link": info.get("webpage_url") or url,
                    "filepath": filepath,
                    "platform": (info.get("extractor_key") or "external").lower(),
                }, filepath

        try:
            return await asyncio.get_event_loop().run_in_executor(None, _run)
        except Exception:
            return None


Resolver = MultiResolver()
