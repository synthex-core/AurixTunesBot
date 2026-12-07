"""Optional coloured inline buttons (Telegram update, Feb 2026).

Off by default. Turn on with BUTTON_STYLE=1 in .env. It only does something when the installed
pyrogram/kurigram version actually has a `style` argument on InlineKeyboardButton; otherwise it is a no-op.
"""
import inspect
import os

RULES = (
    ("danger", ("close", "forceclose", "ADMIN Stop")),
    ("success", ("ADMIN Resume", "ADMIN Replay", "MusicStream")),
    ("primary", ("ADMIN Pause", "ADMIN Skip", "ADMIN  UpVote", "settings_helper", "GetQueued", "GetTimer")),
)


def _style_for(data):
    if not isinstance(data, str):
        return None
    for name, prefixes in RULES:
        if data.startswith(prefixes):
            return name
    return None


def apply():
    if os.getenv("BUTTON_STYLE", "0") != "1":
        return
    try:
        from pyrogram.types import InlineKeyboardButton
        if "style" not in inspect.signature(InlineKeyboardButton.__init__).parameters:
            return
        try:
            from pyrogram.enums import ButtonStyle
            values = {"primary": ButtonStyle.PRIMARY, "success": ButtonStyle.SUCCESS, "danger": ButtonStyle.DANGER}
        except Exception:
            values = {"primary": "primary", "success": "success", "danger": "danger"}
        original = InlineKeyboardButton.__init__

        def patched(self, *args, **kwargs):
            name = None if "style" in kwargs else _style_for(kwargs.get("callback_data"))
            if name:
                try:
                    return original(self, *args, style=values[name], **kwargs)
                except Exception:
                    pass
            return original(self, *args, **kwargs)

        InlineKeyboardButton.__init__ = patched
    except Exception:
        pass


apply()
