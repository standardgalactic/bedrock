import ast
import json
from collections import Counter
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

survey = Path("reports/layout-survey-20261221T203421694308Z")
layouts = {
    r["git_blob_sha"]: r
    for r in read_jsonl(survey / "layouts.jsonl")
}
folder = Path("derived/legacy-corpus-20261221T204138472110Z")
reports = read_jsonl(folder / "manifest.jsonl")

wanted = {
    "stack/The Drying Paint Saga.mhtml",
    "stack/Planetary Megastructures.mhtml",
    "stack/Dynamic Embodiment in Music Cognition.mhtml",
    "stack/Innovative School System Designs - Grok.mhtml",
}

def classes(node):
    return node.attrs.get("class", "").split()

def has_body_ancestor(node):
    node = node.parent
    while node is not None:
        if "whitespace-pre-wrap" in classes(node):
            return True
        node = node.parent
    return False

for report in reports:
    if not wanted.intersection(report["sources"]):
        continue
    layout = layouts[report["source_family"]]
    msg = BytesParser(policy=policy.default).parsebytes(
        Path(report["input_file"]).read_bytes()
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
        print("NO HTML:", report["sources"])
        continue

    html = (part.get_payload(decode=True) or b"").decode(layout["charset"])
    parser = Tree()
    parser.feed(html)
    nodes = list(parser.root.walk())
    bodies = [
        n for n in nodes
        if "whitespace-pre-wrap" in classes(n) and not has_body_ancestor(n)
    ]

    print("\nSOURCE:", json.dumps(report["sources"]))
    print("HOST:", layout.get("host"))
    print("Selected body candidates:", len(bodies))

    for body in bodies[:2]:
        print("BODY:", json.dumps(" ".join(body.text().split())[:120]))
        node = body
        for depth in range(5):
            if node is None:
                break
            attrs = {
                k: v[:220] for k, v in node.attrs.items()
                if k in {"class", "role", "aria-label"}
                or k.startswith("data-")
            }
            print("ANCESTOR", depth, node.tag, json.dumps(attrs))
            node = node.parent

    outside = [
        n for n in nodes
        if "markdown" in classes(n)
        and "whitespace-pre-wrap" not in classes(n)
        and not has_body_ancestor(n)
    ]
    print("Markdown containers outside selected bodies:", len(outside))
    for node in outside[:2]:
        print("UNSELECTED:", json.dumps(
            " ".join(node.text().split())[:180]
        ))
