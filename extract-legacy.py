#!/usr/bin/env python3
import ast
import hashlib
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

# Import parser classes without running the earlier extraction script.
module = ast.parse(Path("extract-explicit.py").read_text())
definitions = [
    n for n in module.body
    if isinstance(n, ast.ClassDef) and n.name in {"Node", "Tree"}
]
namespace = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]),
    "parser_definitions", "exec"
), namespace)
Tree = namespace["Tree"]

def classes(node):
    return node.attrs.get("class", "").split()

def body_ancestor(node):
    node = node.parent
    while node is not None:
        if "whitespace-pre-wrap" in classes(node):
            return True
        node = node.parent
    return False

def enclosing_row(node):
    node = node.parent
    while node is not None:
        if {"group", "w-full"}.issubset(classes(node)):
            return node
        node = node.parent
    return None

def outside_body(node, row):
    current = node
    while current is not None and current is not row:
        if "whitespace-pre-wrap" in classes(current):
            return False
        current = current.parent
    return True

survey = Path("reports/layout-survey-20261221T203421694308Z")
groups = defaultdict(list)
for line in (survey / "layouts.jsonl").read_text().splitlines():
    record = json.loads(line)
    if record["family"] == "legacy_body_containers":
        groups[record["git_blob_sha"]].append(record)

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"legacy-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()
evidence_counts = Counter()
started = time.perf_counter()

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for number, (sha, aliases) in enumerate(sorted(groups.items()), 1):
        item = aliases[0]
        sources = sorted(a["source"] for a in aliases)
        report = {
            "source_family": sha,
            "sources": sources,
            "input_file": item["local_source"],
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
            url = str(msg.get("Snapshot-Content-Location", ""))
            part = next(
                (p for p in parts
                 if start_id and p.get("Content-ID") == start_id), None
            )
            if part is None:
                part = next(
                    (p for p in parts if url and
                     str(p.get("Content-Location", "")) == url), None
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
            parser = Tree()
            parser.feed(html)
            parser.close()

            bodies = [
                n for n in parser.root.walk()
                if "whitespace-pre-wrap" in classes(n)
                and not body_ancestor(n)
            ]
            if not bodies:
                raise ValueError("No outer message-body candidates")

            row_counts = Counter(
                id(row) for body in bodies
                if (row := enclosing_row(body)) is not None
            )
            turns = []

            for body in bodies:
                row = enclosing_row(body)
                flags = []
                prompt_evidence = False
                response_evidence = False

                if row is not None:
                    avatar_labels = {
                        n.attrs.get("alt", "").strip().casefold()
                        for n in row.walk()
                        if n.tag == "img" and outside_body(n, row)
                    }
                    prompt_evidence = bool(avatar_labels & {
                        "nate guimond", "you", "user"
                    })
                    assistant_avatar = bool(avatar_labels & {
                        "chatgpt", "openai", "assistant"
                    })
                    assistant_style = bool(set(classes(row)) & {
                        "bg-gray-50", "dark:bg-[#444654]"
                    })
                    markdown = any(
                        "markdown" in classes(n) for n in body.walk()
                    )
                    response_evidence = (
                        assistant_avatar or (assistant_style and markdown)
                    )
                    if row_counts[id(row)] > 1:
                        flags.append("multiple_body_candidates_in_row")
                else:
                    flags.append("no_recognised_message_row")

                if prompt_evidence and not response_evidence:
                    role, evidence = "prompt", "outside_body_user_avatar"
                elif response_evidence and not prompt_evidence:
                    role, evidence = (
                        "response", "assistant_avatar_or_style_and_markdown"
                    )
                else:
                    role, evidence = "unknown", "insufficient_or_conflicting"
                    flags.append("speaker_unresolved")

                text = body.text().strip()
                if not text:
                    flags.append("empty_text_possible_nontext_message")

                turns.append({
                    "turn": len(turns) + 1,
                    "role": role,
                    "text": text,
                    "source_family": sha,
                    "sources": sources,
                    "decoded_html_sha256": html_hash,
                    "html_start_line_column": body.position,
                    "role_evidence": evidence,
                    "rule": "legacy_structural_candidates_v1",
                    "review_flags": flags,
                    "status": "candidate_extraction",
                })

            target = out / f"{sha}.turns.jsonl"
            with target.open("x", encoding="utf-8") as stream:
                for turn in turns:
                    stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

            totals.update(t["role"] for t in turns)
            evidence_counts.update(t["role_evidence"] for t in turns)
            totals["documents_extracted"] += 1
            flagged = sum(bool(t["review_flags"]) for t in turns)
            if report["flags"] or flagged:
                totals["documents_with_review_flags"] += 1
            report.update({
                "status": "extracted",
                "output_file": str(target),
                "turns": len(turns),
                "roles": dict(Counter(t["role"] for t in turns)),
                "turns_with_flags": flagged,
            })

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
print("Role evidence:", json.dumps(dict(evidence_counts), indent=2))
print(f"\nSaved: {out}")
