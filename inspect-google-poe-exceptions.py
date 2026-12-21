import ast
import json
from collections import Counter
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

folder = Path("derived/google-poe-corpus-20261221T211400875874Z")
reports = rows(folder / "manifest.jsonl")
survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")
layouts = {r["git_blob_sha"]: r for r in rows(survey)}

module = ast.parse(Path("extract-explicit.py").read_text())
definitions = [
    n for n in module.body
    if isinstance(n, ast.ClassDef) and n.name in {"Node", "Tree"}
]
ns = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "parser", "exec"
), ns)

for report in reports:
    if report["status"] == "extracted":
        if not report.get("turns_with_flags"):
            continue
        print("\nFLAGGED:", json.dumps(report["sources"]))
        for turn in rows(Path(report["output_file"])):
            if turn["review_flags"]:
                print(
                    f'Turn {turn["turn"]} {turn["role"]}:',
                    turn["review_flags"]
                )
                for segment in turn["body_segments"]:
                    print(
                        f'  Part {segment["part"]}:',
                        json.dumps(" ".join(segment["text"].split())[:300])
                    )
        continue

    print("\nERROR:", json.dumps(report["sources"]), report.get("error"))
    layout = layouts[report["source_family"]]
    msg = BytesParser(policy=policy.default).parsebytes(
        Path(layout["local_source"]).read_bytes()
    )
    parts = [p for p in msg.walk() if p.get_content_type() == "text/html"]
    start_id = msg.get_param("start")
    url = str(msg.get("Snapshot-Content-Location", ""))
    part = next(
        (p for p in parts if start_id and p.get("Content-ID") == start_id),
        None
    )
    if part is None:
        part = next(
            (p for p in parts if url and str(p.get("Content-Location", "")) == url),
            parts[0] if parts else None
        )
    if part is None:
        print("No HTML part")
        continue

    parser = ns["Tree"]()
    parser.feed(
        (part.get_payload(decode=True) or b"").decode(layout["charset"])
    )
    counts = Counter()
    examples = {}

    for node in parser.root.walk():
        if node.tag in {"button", "script", "style", "svg"}:
            continue
        hints = tuple(
            c for c in node.attrs.get("class", "").split()
            if any(w in c.casefold() for w in (
                "human", "bot", "message", "markdown", "query", "response"
            ))
        )
        custom = any(w in node.tag for w in ("message", "query", "response"))
        if not hints and not custom:
            continue
        preview = " ".join(node.text().split())
        if len(preview) < 30:
            continue
        signature = (node.tag, hints)
        counts[signature] += 1
        examples.setdefault(signature, preview[:220])

    for signature, count in counts.most_common(30):
        print("COUNT:", count, "SIGNATURE:", signature)
        print("PREVIEW:", json.dumps(examples[signature]))
    if not counts:
        print("No recognised message-related structural hints.")
