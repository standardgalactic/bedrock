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
namespace = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "parser", "exec"
), namespace)
Tree = namespace["Tree"]

survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")
records = sorted(
    [
        r for r in read_jsonl(survey)
        if r["family"] == "turn_containers_without_roles"
    ],
    key=lambda r: r["source"]
)

print("Sources:", len(records))
print("Hosts:", dict(Counter(r.get("host") for r in records)))
if not records:
    raise SystemExit("No matching sources")

positions = sorted({0, len(records)//2, len(records)-1})
for position in positions:
    record = records[position]
    msg = BytesParser(policy=policy.default).parsebytes(
        Path(record["local_source"]).read_bytes()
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
        print("NO HTML:", record["source"])
        continue

    parser = Tree()
    parser.feed(
        (part.get_payload(decode=True) or b"").decode(record["charset"])
    )
    containers = [
        n for n in parser.root.walk()
        if n.attrs.get("data-testid", "").startswith("conversation-turn")
    ]

    print("\nSOURCE:", json.dumps(record["source"]))
    print("HOST:", record.get("host"), "CONTAINERS:", len(containers))

    for container in containers[:2]:
        attributes = {
            k: v[:240] for k, v in container.attrs.items()
            if k in {"class", "role", "aria-label"}
            or k.startswith("data-")
        }
        print("\nCONTAINER:", container.tag, json.dumps(attributes))

        avatars = [
            n.attrs.get("alt", "")
            for n in container.walk() if n.tag == "img"
        ]
        print("IMAGE LABELS:", json.dumps(avatars[:6]))

        labels = []
        bodies = []
        for node in container.walk():
            classes = node.attrs.get("class", "").split()
            if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"} or "sr-only" in classes:
                label = " ".join(node.text().split())
                if label:
                    labels.append(label[:160])
            if "whitespace-pre-wrap" in classes or "markdown" in classes:
                bodies.append(node)

        print("HEADINGS/LABELS:", json.dumps(labels[:6]))
        print("BODY CANDIDATES:", len(bodies))

        if bodies:
            body = bodies[0]
            print("BODY PREVIEW:", json.dumps(
                " ".join(body.text().split())[:180]
            ))
            node = body
            for depth in range(4):
                if node is None:
                    break
                print("BODY ANCESTOR", depth, node.tag, json.dumps({
                    k: v[:240] for k, v in node.attrs.items()
                    if k in {"class", "role", "aria-label"}
                    or k.startswith("data-")
                }))
                if node is container:
                    break
                node = node.parent
