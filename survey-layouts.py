#!/usr/bin/env python3
import codecs
import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

class Markers(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.counts = Counter()
        self.roles = Counter()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if "data-message-author-role" in attrs:
            self.roles[attrs["data-message-author-role"]] += 1
        if attrs.get("data-testid", "").startswith("conversation-turn"):
            self.counts["conversation_turn"] += 1
        if "whitespace-pre-wrap" in classes:
            self.counts["legacy_body"] += 1
        if "markdown" in classes:
            self.counts["markdown"] += 1
        if {"group", "w-full"}.issubset(classes):
            self.counts["legacy_row"] += 1

    handle_startendtag = handle_starttag

def decode_html(part):
    payload = part.get_payload(decode=True) or b""
    match = re.search(
        br'charset\s*=\s*["\x27]?\s*([A-Za-z0-9._-]+)',
        payload[:8192], re.I
    )
    charset = part.get_content_charset() or (
        match.group(1).decode("ascii") if match else "utf-8"
    )
    if payload.startswith(codecs.BOM_UTF8):
        charset = "utf-8-sig"
    # Decoding failures are recorded, not silently replaced.
    return payload.decode(charset), charset

commit = Path("source-commit.txt").read_text().strip()
manifest = Path("raw/academizer") / commit / "manifest.jsonl"
sources = [
    json.loads(line)
    for line in manifest.read_text(encoding="utf-8").splitlines()
]
run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"layout-survey-{run}"
out.mkdir(parents=True, exist_ok=False)

families = Counter()
hosts = Counter()
cache = {}
started = time.perf_counter()

with (out / "layouts.jsonl").open("x", encoding="utf-8") as stream:
    for number, source in enumerate(sources, 1):
        sha = source["git_blob_sha"]
        if sha not in cache:
            detail = {"flags": []}
            try:
                raw = Path(source["local_source"]).read_bytes()
                if not raw:
                    detail["family"] = "empty"
                elif source["format"] != "mime_archive":
                    text = raw.decode("utf-8")
                    detail["explicit_text_labels"] = len(re.findall(
                        r"(?m)^[ \t]*(?:Human|AI):[ \t]*\r?$", text
                    ))
                    detail["bold_line_starts"] = len(re.findall(
                        r"(?m)^\*\*", text
                    ))
                    detail["family"] = (
                        "labelled_text_candidate"
                        if detail["explicit_text_labels"]
                        else "non_mime_needs_inspection"
                    )
                else:
                    msg = BytesParser(policy=policy.default).parsebytes(raw)
                    subject = str(msg.get("Subject", ""))
                    if (
                        len(subject) > 256
                        or any(ord(c) < 32 for c in subject)
                        or "=?utf-8?" in subject.casefold()
                    ):
                        detail["flags"].append("suspicious_saved_page_title")

                    root_url = str(msg.get("Snapshot-Content-Location", ""))
                    detail["host"] = urlsplit(root_url).hostname
                    parts = [
                        p for p in msg.walk()
                        if p.get_content_type() == "text/html"
                    ]
                    start_id = msg.get_param("start")
                    selected = next(
                        (p for p in parts
                         if start_id and p.get("Content-ID") == start_id),
                        None
                    )
                    if selected is None:
                        selected = next(
                            (p for p in parts if root_url and
                             str(p.get("Content-Location", "")) == root_url),
                            None
                        )
                    if selected is None and parts:
                        selected = parts[0]
                        detail["flags"].append("first_html_part_fallback")
                    if selected is None:
                        raise ValueError("No HTML part found")

                    html, charset = decode_html(selected)
                    parser = Markers()
                    parser.feed(html)
                    detail.update({
                        "charset": charset,
                        "role_attributes": dict(parser.roles),
                        "markers": dict(parser.counts),
                        "replacement_characters": html.count("\ufffd"),
                    })
                    if parser.roles.get("user") or parser.roles.get("assistant"):
                        detail["family"] = "explicit_roles"
                    elif parser.counts["conversation_turn"]:
                        detail["family"] = "turn_containers_without_roles"
                    elif parser.counts["legacy_body"]:
                        detail["family"] = "legacy_body_containers"
                    else:
                        detail["family"] = "other_html"

            except Exception as error:
                detail["family"] = "inspection_error"
                detail["error"] = str(error)
            cache[sha] = detail

        detail = cache[sha]
        record = {
            "source": source["source"],
            "git_blob_sha": sha,
            "local_source": source["local_source"],
            "title_from_filename": source["filename_title"],
            **detail,
        }
        families[detail["family"]] += 1
        if detail.get("host"):
            hosts[detail["host"]] += 1
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.flush()

        if number % 50 == 0 or number == len(sources):
            print(
                f"{number}/{len(sources)} inspected "
                f"({time.perf_counter()-started:.1f}s)",
                flush=True
            )

summary = {
    "source_paths": len(sources),
    "distinct_blobs_inspected": len(cache),
    "families_by_source_path": dict(families),
    "hosts_by_source_path": dict(hosts),
}
(out / "summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(summary, ensure_ascii=False, indent=2))
print(f"\nSaved: {out}")
