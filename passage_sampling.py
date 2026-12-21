import re

ADMIN = re.compile(
    r"^(?:"
    r"(?:another\s+)?(?:a\s+)?(?:complete\s+|full\s+|updated\s+)?"
    r"list\s+of\s+.*(?:topics|theses).*"
    r"|(?:a\s+)?summary\s+of\s+(?:the\s+)?original\s+ideas[.!]?"
    r"|(?:please\s+)?(?:continue|go on|thanks|thank you|ok|okay|sure|yes|no)[.!]?"
    r")$",
    re.I,
)

def candidates(turns, role, max_chars):
    items, excluded = [], []
    for turn in turns:
        if turn["role"] != role:
            continue
        segments = turn.get("body_segments") or [{
            "part": 1, "text": turn["text"]
        }]
        for segment in segments:
            text = " ".join(segment["text"].split())
            provenance = {
                "role": role,
                "turn": turn["turn"],
                "part": segment["part"],
                "turn_review_flags": turn.get("review_flags", []),
            }
            if role == "prompt" and len(text) <= 240 and ADMIN.fullmatch(text):
                excluded.append({
                    **provenance,
                    "text": text,
                    "reason": "short_administrative_request",
                })
                continue

            windows = []
            start = 0
            while start < len(text):
                while start < len(text) and text[start].isspace():
                    start += 1
                if start >= len(text):
                    break
                end = min(start + max_chars, len(text))
                if end < len(text):
                    space = text.rfind(" ", start + 1, end)
                    if space > start:
                        end = space
                excerpt = text[start:end]
                if len(excerpt) >= 20:
                    windows.append({
                        **provenance,
                        "text": excerpt,
                        "normalized_segment_span": [start, end],
                    })
                start = end

            # Limit the influence of very long pasted segments.
            if windows:
                positions = sorted({0, len(windows)//2, len(windows)-1})
                items.extend(windows[i] for i in positions)

    return items, excluded
