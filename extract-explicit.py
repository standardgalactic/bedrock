#!/usr/bin/env python3
import hashlib
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

SURVEY = Path("reports/layout-survey-20261221T203421694308Z")
records = [
    json.loads(line)
    for line in (SURVEY / "layouts.jsonl").read_text().splitlines()
]
groups = defaultdict(list)
for record in records:
    if record["family"] == "explicit_roles":
        groups[record["git_blob_sha"]].append(record)

class Node:
    def __init__(self, tag="", attrs=(), parent=None, position=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.position = position
        self.children = []

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def text(self):
        if self.tag in {"head", "script", "style", "button", "svg"}:
            return ""
        body = "".join(
            child.text() if isinstance(child, Node) else child
            for child in self.children
        )
        if self.tag in {
            "p", "div", "li", "pre", "br", "tr",
            "h1", "h2", "h3", "h4", "blockquote"
        }:
            return "\n" + body + "\n"
        return body

class Tree(HTMLParser):
    void = {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr"
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.current = self.root
        self.unmatched_end_tags = 0

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current, self.getpos())
        self.current.children.append(node)
        if tag not in self.void:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        node = self.current
        while node.parent is not None:
            if node.tag == tag:
                self.current = node.parent
                return
            node = node.parent
        if tag not in self.void:
            self.unmatched_end_tags += 1

    def handle_data(self, text):
        self.current.children.append(text)

def role_ancestor(node):
    node = node.parent
    while node is not None:
        if "data-message-author-role" in node.attrs:
            return True
        node = node.parent
    return False

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"explicit-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()
started = time.perf_counter()

print(
    f"{sum(map(len, groups.values()))} source paths; "
    f"{len(groups)} distinct blobs",
    flush=True
)

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for number, (sha, aliases) in enumerate(sorted(groups.items()), 1):
        item = aliases[0]
        sources = sorted(a["source"] for a in aliases)
        report = {
            "git_blob_sha": sha,
            "sources": sources,
            "input_file": item["local_source"],
            "rule": "explicit_html_roles_v1",
            "flags": [],
        }
        try:
            raw = Path(item["local_source"]).read_bytes()
            actual = hashlib.sha1(
                f"blob {len(raw)}\0".encode("ascii") + raw
            ).hexdigest()
            if actual != sha:
                raise ValueError("Source blob hash mismatch")

            msg = BytesParser(policy=policy.default).parsebytes(raw)
            parts = [
                p for p in msg.walk()
                if p.get_content_type() == "text/html"
            ]
            start_id = msg.get_param("start")
            root_url = str(msg.get("Snapshot-Content-Location", ""))
            part = next(
                (p for p in parts
                 if start_id and p.get("Content-ID") == start_id), None
            )
            if part is None:
                part = next(
                    (p for p in parts if root_url and
                     str(p.get("Content-Location", "")) == root_url), None
                )
            if part is None:
                if not parts:
                    raise ValueError("No HTML part")
                part = parts[0]
                report["flags"].append("first_html_part_fallback")

            html = (part.get_payload(decode=True) or b"").decode(
                item["charset"]
            )
            html_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
            tree = Tree()
            tree.feed(html)
            tree.close()

            all_roles = [
                n for n in tree.root.walk()
                if "data-message-author-role" in n.attrs
            ]
            messages = [n for n in all_roles if not role_ancestor(n)]
            if len(messages) != len(all_roles):
                report["flags"].append("nested_role_containers")
            expected = sum(item.get("role_attributes", {}).values())
            if len(all_roles) != expected:
                report["flags"].append("survey_role_count_mismatch")
            if tree.current is not tree.root:
                report["flags"].append("unclosed_html_elements")
            if tree.unmatched_end_tags:
                report["flags"].append("unmatched_html_end_tags")
            if not messages:
                raise ValueError("No outer role containers extracted")

            turns = []
            for node in messages:
                declared = node.attrs["data-message-author-role"]
                role = {"user": "prompt", "assistant": "response"}.get(
                    declared, "unknown"
                )
                text = node.text().strip()
                flags = []
                if not text:
                    flags.append("empty_text_possible_nontext_message")
                if role == "unknown":
                    flags.append("unmapped_declared_role")
                if any(
                    "data-message-author-role" in child.attrs
                    for child in node.walk() if child is not node
                ):
                    flags.append("nested_role_container")

                turns.append({
                    "turn": len(turns) + 1,
                    "role": role,
                    "declared_role": declared,
                    "text": text,
                    "source_family": sha,
                    "sources": sources,
                    "decoded_html_sha256": html_hash,
                    "html_start_line_column": node.position,
                    "message_id": node.attrs.get("data-message-id"),
                    "rule": "explicit_html_roles_v1",
                    "review_flags": flags,
                    "status": "candidate_extraction",
                })
                totals[role] += 1
                if not text:
                    totals["empty_text"] += 1

            target = out / f"{sha}.turns.jsonl"
            with target.open("x", encoding="utf-8") as stream:
                for turn in turns:
                    stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

            report.update({
                "status": "extracted",
                "output_file": str(target),
                "turns": len(turns),
                "roles": dict(Counter(t["role"] for t in turns)),
                "turns_with_flags": sum(
                    bool(t["review_flags"]) for t in turns
                ),
            })
            totals["documents_extracted"] += 1
            if report["flags"] or report["turns_with_flags"]:
                totals["documents_with_review_flags"] += 1

        except Exception as error:
            report.update({"status": "error", "error": str(error)})
            totals["document_errors"] += 1

        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")
        manifest.flush()
        if number % 50 == 0 or number == len(groups):
            print(
                f"{number}/{len(groups)} blobs processed "
                f"({time.perf_counter()-started:.1f}s)",
                flush=True
            )

print(json.dumps(dict(totals), indent=2))
print(f"\nSaved: {out}")
