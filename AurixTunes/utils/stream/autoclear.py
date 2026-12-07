import os

from config import autoclean
from AurixTunes.misc import db

DOWNLOAD_DIR = "downloads"
MAX_CACHED_FILES = 25
MAX_CACHE_BYTES = 250 * 1024 * 1024  # 250 MB hard cap


def _active_protected_paths() -> set:
    """Return every file path (and its _lvl.flac companion) currently playing or queued in ANY chat."""
    protected = set(autoclean)
    for items in list(db.values()):
        for item in items or []:
            fp = item.get("file")
            if fp and isinstance(fp, str):
                protected.add(fp)
                base, _ = os.path.splitext(fp)
                protected.add(f"{base}_lvl.flac")
    return {os.path.abspath(p) for p in protected if isinstance(p, str) and not p.startswith("http")}


def _prune_download_cache():
    if not os.path.isdir(DOWNLOAD_DIR):
        return
    try:
        protected = _active_protected_paths()
        entries = []
        total_size = 0
        for name in os.listdir(DOWNLOAD_DIR):
            full = os.path.join(DOWNLOAD_DIR, name)
            if os.path.isfile(full):
                st = os.stat(full)
                entries.append((st.st_mtime, st.st_size, os.path.abspath(full)))
                total_size += st.st_size
        entries.sort(key=lambda x: x[0])
        while entries and (len(entries) > MAX_CACHED_FILES or total_size > MAX_CACHE_BYTES):
            _, sz, full = entries.pop(0)
            if full in protected:
                continue
            try:
                os.remove(full)
                total_size -= sz
            except Exception:
                pass
    except Exception:
        pass


async def auto_clean(popped):
    try:
        rem = popped["file"]
        if rem in autoclean:
            autoclean.remove(rem)
        protected = _active_protected_paths()
        if (
            "vid_" not in rem
            and "live_" not in rem
            and "index_" not in rem
            and not str(rem).startswith("http")
            and os.path.isfile(rem)
            and os.path.abspath(rem) not in protected
        ):
            if rem.endswith(".mp4") or os.path.getsize(rem) > 25 * 1024 * 1024:
                try:
                    os.remove(rem)
                except Exception:
                    pass
        _prune_download_cache()
    except Exception:
        pass
