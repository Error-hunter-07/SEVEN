"""Prepare prose for speech without changing the visible answer."""
import re
import textwrap


def chunks(text):
    text = re.sub(r"\x60{3}[\s\S]*?(?:\x60{3}|$)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+|[*#_\x60>]", " ", text)
    # Pronunciation aliases apply only to spoken prose.
    text = re.sub(r"\bcache\b", "cash", text, flags=re.IGNORECASE)
    for sentence in re.split(r"(?<=[.!?।])\s+|\n+", text):
        for part in textwrap.wrap(sentence.strip(), width=150):
            # A language tag applies to a whole synthesis call. Split at
            # script boundaries so English technical names keep their voice.
            language = None
            start = 0
            for match in re.finditer(r"[A-Za-z]+|[\u0900-\u0963\u0970-\u097f]+", part):
                current = "en" if match[0].isascii() else "hi"
                if language and current != language:
                    yield language, part[start:match.start()].strip()
                    start = match.start()
                language = current
            if language or any(c.isdigit() for c in part):
                yield language or "en", part[start:].strip()
