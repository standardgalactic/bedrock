import ast
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

module = ast.parse(Path("extract-explicit.py").read_text())
definitions = [
    n for n in module.body
    if isinstance(n, ast.ClassDef) and n.name in {"Node", "Tree"}
]
ns = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "parser", "exec"
), ns)
Tree = ns["Tree"]

def classes(node):
    return set(node.attrs.get("class", "").split())

def is_turn(node):
    return node.attrs.get("data-testid", "").startswith("conversation-turn")

def ancestor_matching(node, predicate, stop=None):
    node = node.parent
    while node is not None and node is not stop:
        if predicate(node):
            return True
        node = node.parent
    return False

def is_body(node):
    return "whitespace-pre-wrap" in classes(node)

survey = Path("reports/layout-survey-20261221T203421694308Z")
groups = defaultdict(list)
for record in read_jsonl(survey / "layouts.jsonl"):
    if record["family"] == "turn_containers_without_roles":
        groups[record["git_blob_sha"]].append(record)

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"turn-container-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for number, (sha, aliases) in enumerate(sorted(groups.items()), 1):
        item = aliases[0]
        sources = sorted(a["source"] for a in aliases)
        report = {
            "source_family": sha,
            "sources": sources,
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
            containers = [
                n for n in parser.root.walk()
                if is_turn(n) and not ancestor_matching(n, is_turn)
            ]
            if not containers:
                raise ValueError("No conversation-turn containers")

            turns = []
            for container in containers:
                bodies = [
                    n for n in container.walk()
                    if is_body(n)
                    and not ancestor_matching(n, is_body, container)
                ]
                flags = []
                if not bodies:
                    text = container.text().strip()
                    flags.append("whole_container_fallback_needs_review")
                else:
                    text = "\n\n".join(n.text().strip() for n in bodies)
                    if len(bodies) > 1:
                        flags.append("multiple_outer_body_candidates")

                # Examine avatar labels outside message bodies only.
                avatars = {
                    n.attrs.get("alt", "").strip().casefold()
                    for n in container.walk()
                    if n.tag == "img"
                    and not ancestor_matching(n, is_body, container)
                }
                user = bool(avatars & {"user", "you", "nate guimond"})
                assistant_style = bool(classes(container) & {
                    "bg-gray-50", "dark:bg-[#444654]"
                })
                markdown = any(
                    "markdown" in classes(n)
                    for body in bodies for n in body.walk()
                )
                assistant = assistant_style and markdown

                if user and not assistant:
                    role, evidence = "prompt", "outside_body_user_avatar"
                elif assistant and not user:
                    role, evidence = (
                        "response", "assistant_style_and_markdown"
                    )
                else:
                    role, evidence = "unknown", "insufficient_or_conflicting"
                    flags.append("speaker_unresolved")

                if not text.strip():
                    flags.append("empty_text_possible_nontext_message")

                segments = [
                    {
                        "part": i + 1,
                        "text": node.text().strip(),
                        "html_start_line_column": node.position,
                    }
                    for i, node in enumerate(bodies or [container])
                ]
                turns.append({
                    "turn": len(turns)+1,
                    "body_segments": segments,
                    "segment_relation": (
                        "unresolved" if len(segments) > 1
                        else "single_segment"
                    ),
                    "role": role,
                    "text": text,
                    "source_family": sha,
                    "sources": sources,
                    "source_turn_id": container.attrs.get("data-testid"),
                    "html_start_line_column": container.position,
                    "decoded_html_sha256": html_hash,
                    "role_evidence": evidence,
                    "rule": "chatgpt_turn_containers_v2",
                    "review_flags": flags,
                    "status": "candidate_extraction",
                })

            target = out / f"{sha}.turns.jsonl"
            with target.open("x", encoding="utf-8") as stream:
                for turn in turns:
                    stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

            counts = Counter(t["role"] for t in turns)
            flagged = sum(bool(t["review_flags"]) for t in turns)
            totals.update(counts)
            totals["documents_extracted"] += 1
            if flagged:
                totals["documents_with_review_flags"] += 1
            report.update({
                "status": "extracted",
                "output_file": str(target),
                "turns": len(turns),
                "roles": dict(counts),
                "turns_with_flags": flagged,
            })

        except Exception as error:
            report.update({"status": "error", "error": str(error)})
            totals["document_errors"] += 1
            print("ERROR:", json.dumps(sources), str(error))

        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")
        manifest.flush()
        if number % 25 == 0 or number == len(groups):
            print(f"{number}/{len(groups)} blobs processed", flush=True)

print(json.dumps(dict(totals), indent=2))
print(f"\nSaved: {out}")
