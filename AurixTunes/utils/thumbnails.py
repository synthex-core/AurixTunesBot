import config


async def gen_thumb(videoid: str):
    if not videoid or str(videoid).strip().lower() in ("none", "", "null"):
        return config.STREAM_IMG_URL
    return f"https://i.ytimg.com/vi/{videoid}/hqdefault.jpg"
