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
    "stack/Cognitive Insurgency Framework.mhtml",
    "stack/Blender script rendering issue and solutions · GitHub Copilot.mhtml",
    "stack/Cytoelectric fields.mhtml",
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
        print("NO HTML:", record["source"])
        continue

    parser = ns["Tree"]()
    parser.feed(
        (part.get_payload(decode=True) or b"").decode(record["charset"])
    )
    counts = Counter()
    examples = {}

    for node in parser.root.walk():
        if node.tag in {"script", "style", "button", "svg"}:
            continue
        tokens = node.attrs.get("class", "").split()
        hints = [
            token for token in tokens
            if any(word in token.casefold() for word in (
                "message", "query", "response", "markdown", "chatbubble"
            ))
        ]
        testid = node.attrs.get("data-testid", "")
        custom = any(word in node.tag for word in ("query", "response", "message"))
        if not (hints or custom or (
            testid and any(w in testid.casefold() for w in ("message", "chat"))
        )):
            continue

        preview = " ".join(node.text().split())
        if len(preview) < 30:
            continue
        signature = (node.tag, tuple(hints), testid)
        counts[signature] += 1
        if signature not in examples:
            parent = node.parent
            examples[signature] = {
                "attributes": {
                    k: v[:200] for k, v in node.attrs.items()
                    if k != "class" and (
                        k.startswith("data-") or k in {"role", "aria-label"}
                    )
                },
                "parent_class": (
                    parent.attrs.get("class", "")[:240] if parent else ""
                ),
                "preview": preview[:180],
            }

    print("\nSOURCE:", json.dumps(record["source"]))
    print("HOST:", record.get("host"))
    for signature, count in counts.most_common(20):
        print("COUNT:", count, "SIGNATURE:", signature)
        print(json.dumps(examples[signature], ensure_ascii=True))
    if not counts:
        print("No recognised structural hints.")
