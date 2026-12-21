import ast
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

def rows(path):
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
    return node.attrs.get("class", "").split()

def visible(node):
    if node.tag in {
        "head", "script", "style", "button", "svg", "mat-icon", "md-icon"
    }:
        return ""
    text = "".join(
        visible(child) if hasattr(child, "tag") else child
        for child in node.children
    )
    if node.tag in {
        "p", "div", "li", "pre", "br", "tr",
        "h1", "h2", "h3", "h4", "blockquote"
    }:
        return "\n" + text + "\n"
    return text

def role(node, host):
    if host == "poe.com":
        human = any(
            c.startswith(("Message_humanMessageBubble__", "Message_rightSideMessageBubble__")) for c in classes(node)
        )
        bot = any(
            c.startswith(("Message_botMessageBubble__", "Message_leftSideMessageBubble__")) for c in classes(node)
        )
        if human != bot:
            return "prompt" if human else "response"
    else:
        if node.tag == "user-query":
            return "prompt"
        if node.tag == "model-response":
            return "response"
    return None

def ancestor_matches(node, predicate, stop=None):
    node = node.parent
    while node is not None and node is not stop:
        if predicate(node):
            return True
        node = node.parent
    return False

def body_match(node, host, speaker):
    tokens = classes(node)
    if host == "poe.com":
        return any(c.startswith(("Markdown_markdownContainer__", "Message_plaintext__")) for c in tokens)
    if speaker == "prompt":
        return "query-text" in tokens
    return node.tag == "message-content" and "model-response-text" in tokens

survey = Path("reports/layout-survey-20261221T203421694308Z")
groups = defaultdict(list)
for record in rows(survey / "layouts.jsonl"):
    if record.get("host") not in {
        "gemini.google.com", "bard.google.com", "poe.com"
    }:
        continue
    if record["source"] == "stack/poe-chat-list.mhtml":
        continue
    groups[record["git_blob_sha"]].append(record)

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"google-poe-corpus-{run}"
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
                raise ValueError("Source hash mismatch")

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

            html = (part.get_payload(decode=True) or b"").decode(item["charset"])
            html_hash = hashlib.sha256(html.encode("utf-8")).hexdigest()
            parser = Tree()
            parser.feed(html)
            parser.close()

            containers = [
                n for n in parser.root.walk()
                if role(n, host) is not None
                and not ancestor_matches(n, lambda a: role(a, host) is not None)
            ]
            if not containers:
                raise ValueError("No supported provider message containers")

            events = []
            if host == "poe.com":
                for node in parser.root.walk():
                    if any(
                        c.startswith("Message_commandRow__")
                        for c in classes(node)
                    ):
                        events.append({
                            "kind": "provider_interface_event",
                            "text": visible(node).strip(),
                            "html_start_line_column": node.position,
                        })

            turns = []
            for container in containers:
                speaker = role(container, host)
                predicate = lambda n: body_match(n, host, speaker)
                bodies = [
                    n for n in container.walk()
                    if predicate(n)
                    and not ancestor_matches(n, predicate, container)
                ]
                flags = []
                if not bodies:
                    bodies = [container]
                    flags.append("whole_message_fallback_needs_review")
                if len(bodies) > 1:
                    flags.append("multiple_body_segments")

                segments = [
                    {
                        "part": i+1,
                        "text": visible(body).strip(),
                        "html_start_line_column": body.position,
                    }
                    for i, body in enumerate(bodies)
                ]
                text = "\n\n".join(s["text"] for s in segments)
                if not text.strip():
                    flags.append("empty_text_possible_nontext_message")

                turns.append({
                    "turn": len(turns)+1,
                    "role": speaker,
                    "text": text,
                    "body_segments": segments,
                    "segment_relation": (
                        "unresolved" if len(segments) > 1 else "single_segment"
                    ),
                    "source_family": sha,
                    "sources": sources,
                    "host": host,
                    "decoded_html_sha256": html_hash,
                    "html_start_line_column": container.position,
                    "role_evidence": (
                        "poe_human_bot_or_side_bubble_class" if host == "poe.com"
                        else "google_user_query_model_response_element"
                    ),
                    "rule": "google_poe_containers_v2",
                    "status": "candidate_extraction",
                    "review_flags": flags,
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
                "provider_events": events,
            })
            print(json.dumps(sources))
            print(" ", dict(counts), "| flagged:", flagged)

        except Exception as error:
            report.update({"status": "error", "error": str(error)})
            totals["document_errors"] += 1
            print("ERROR:", json.dumps(sources), str(error))

        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")
        manifest.flush()

print("\nTotals:", json.dumps(dict(totals), indent=2))
print(f"Saved: {out}")

if totals.get("document_errors", 0):
    raise SystemExit("Resolve extraction errors before registering this pass.")
Path("reports/latest-google-poe-pass.txt").write_text(
    str(out), encoding="utf-8"
)
