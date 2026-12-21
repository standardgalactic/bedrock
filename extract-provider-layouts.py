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

def candidate(node, host):
    if host == "grok.com":
        return "message-bubble" in classes(node)
    return (
        node.attrs.get("data-testid") == "user-message"
        or "font-claude-message" in classes(node)
    )

def candidate_ancestor(node, host):
    node = node.parent
    while node is not None:
        if candidate(node, host):
            return True
        node = node.parent
    return False

def grok_role(node):
    parent = node.parent
    while parent is not None:
        tokens = classes(parent)
        if {"group", "w-full"}.issubset(tokens):
            end = "items-end" in tokens
            start = "items-start" in tokens
            if end != start:
                return (
                    ("prompt", "grok_right_aligned_bubble")
                    if end else ("response", "grok_left_aligned_bubble")
                )
        parent = parent.parent
    return "unknown", "grok_alignment_unresolved"

survey = Path("reports/layout-survey-20261221T203421694308Z")
groups = defaultdict(list)
for record in read_jsonl(survey / "layouts.jsonl"):
    if record.get("host") in {"grok.com", "claude.ai"}:
        groups[record["git_blob_sha"]].append(record)

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"provider-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for sha, aliases in sorted(groups.items()):
        item = aliases[0]
        host = item["host"]
        sources = sorted(a["source"] for a in aliases)
        report = {
            "source_family": sha, "sources": sources,
            "host": host, "flags": [],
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
                if candidate(n, host) and not candidate_ancestor(n, host)
            ]
            if not containers:
                raise ValueError("No supported message containers found")

            turns = []
            for node in containers:
                if host == "grok.com":
                    role, evidence = grok_role(node)
                else:
                    user = node.attrs.get("data-testid") == "user-message"
                    assistant = "font-claude-message" in classes(node)
                    if user != assistant:
                        role = "prompt" if user else "response"
                        evidence = "claude_provider_message_container"
                    else:
                        role, evidence = "unknown", "conflicting_container"

                text = node.text().strip()
                flags = []
                if role == "unknown":
                    flags.append("speaker_unresolved")
                if not text:
                    flags.append("empty_text_possible_nontext_message")

                turns.append({
                    "turn": len(turns)+1,
                    "role": role,
                    "text": text,
                    "source_family": sha,
                    "sources": sources,
                    "host": host,
                    "role_evidence": evidence,
                    "html_start_line_column": node.position,
                    "decoded_html_sha256": html_hash,
                    "rule": "provider_containers_v1",
                    "status": "candidate_extraction",
                    "review_flags": flags,
                })

            target = out / f"{sha}.turns.jsonl"
            with target.open("x", encoding="utf-8") as stream:
                for turn in turns:
                    stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

            counts = Counter(t["role"] for t in turns)
            totals.update(counts)
            totals["documents_extracted"] += 1
            flagged = sum(bool(t["review_flags"]) for t in turns)
            report.update({
                "status": "extracted",
                "output_file": str(target),
                "turns": len(turns),
                "roles": dict(counts),
                "turns_with_flags": flagged,
            })
            print(json.dumps(sources))
            print(f"  {dict(counts)}; flagged turns: {flagged}")
            if any("Dynamic Embodiment" in s for s in sources):
                for turn in turns[:4]:
                    print(
                        f'  {turn["turn"]} {turn["role"]}: '
                        + json.dumps(" ".join(turn["text"].split())[:150])
                    )

        except Exception as error:
            report.update({"status": "error", "error": str(error)})
            totals["document_errors"] += 1
            print("ERROR:", json.dumps(sources), str(error))

        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")
        manifest.flush()

print("\nTotals:", json.dumps(dict(totals), indent=2))
print(f"Saved: {out}")
