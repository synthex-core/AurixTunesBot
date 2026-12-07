def q(text, expandable=True):
    """Wrap a finished HTML message in a Telegram quote block (long lists collapse until tapped)."""
    body = (text or "").strip()
    if not body or "<blockquote" in body:
        return text
    tag = "<blockquote expandable>" if expandable else "<blockquote>"
    return tag + body + "</blockquote>"
