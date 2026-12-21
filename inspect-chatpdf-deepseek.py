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

module = ast.parse(Path("extract-explicit.py").read_text())
definitions = [
    n for n in module.body
    if isinstance(n, ast.ClassDef) and n.name in {"Node", "Tree"}
]
ns = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "parser", "exec"
), ns)

wanted = {
    "stack/Cytoelectric fields.mhtml",
    "stack/Cognitive Insurgency Framework.mhtml",
}
survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")

for record in rows(survey):
    if record["source"] not in wanted:
        continue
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
        raise SystemExit("No HTML part")

    parser = ns["Tree"]()
    parser.feed(
        (part.get_payload(decode=True) or b"").decode(record["charset"])
    )
    nodes = list(parser.root.walk())
    print("\nSOURCE:", json.dumps(record["source"]))

    if record["host"] == "www.chatpdf.com":
        counts = Counter()
        examples = {}
        for node in nodes:
            tokens = node.attrs.get("class", "").split()
            if "chat-message-row" not in tokens:
                continue
            signature = tuple(tokens)
            counts[signature] += 1
            examples.setdefault(signature, node)
        for signature, count in counts.items():
            node = examples[signature]
            print("ROW:", count, signature)
            print("ATTRIBUTES:", json.dumps(node.attrs))
            print("PREVIEW:", json.dumps(
                " ".join(node.text().split())[:200]
            ))
            print("DIRECT CHILDREN:", [
                (c.tag, c.attrs.get("class", ""))
                for c in node.children if hasattr(c, "tag")
            ])
    else:
        markdown = [
            n for n in nodes
            if "ds-markdown" in n.attrs.get("class", "").split()
        ]
        print("Response Markdown candidates:", len(markdown))
        for body in markdown[:2]:
            print("\nMARKDOWN PREVIEW:", json.dumps(
                " ".join(body.text().split())[:140]
            ))
            node = body
            for depth in range(5):
                if node is None:
                    break
                print("ANCESTOR", depth, node.tag, json.dumps({
                    k: v[:220] for k, v in node.attrs.items()
                }))
                if depth in {1, 2}:
                    for child in node.children:
                        if hasattr(child, "tag"):
                            print(" CHILD:", child.tag, json.dumps({
                                "class": child.attrs.get("class", "")[:180],
                                "preview": " ".join(child.text().split())[:100],
                            }))
                node = node.parent
