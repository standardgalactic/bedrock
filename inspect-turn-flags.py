import ast
import json
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path

def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

definitions = []
for filename, wanted in [
    ("extract-explicit.py", {"Node", "Tree"}),
    ("extract-turn-containers.py", {
        "classes", "is_body", "ancestor_matching"
    }),
]:
    module = ast.parse(Path(filename).read_text())
    definitions.extend(
        node for node in module.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef))
        and node.name in wanted
    )

ns = {"HTMLParser": HTMLParser}
exec(compile(
    ast.Module(body=definitions, type_ignores=[]), "definitions", "exec"
), ns)

folder = Path("derived/turn-container-corpus-20261221T205352090988Z")
survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")
layouts = {r["git_blob_sha"]: r for r in read_jsonl(survey)}

for report in read_jsonl(folder / "manifest.jsonl"):
    if not report.get("turns_with_flags"):
        continue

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
        raise SystemExit("No HTML part found")

    parser = ns["Tree"]()
    parser.feed(
        (part.get_payload(decode=True) or b"").decode(layout["charset"])
    )
    nodes = list(parser.root.walk())
    print("\nSOURCE:", json.dumps(report["sources"]))

    for turn in read_jsonl(Path(report["output_file"])):
        if not turn["review_flags"]:
            continue
        matches = [
            n for n in nodes
            if n.attrs.get("data-testid") == turn["source_turn_id"]
        ]
        print(f'\nTurn {turn["turn"]}, matching containers: {len(matches)}')
        if len(matches) != 1:
            continue
        container = matches[0]
        bodies = [
            n for n in container.walk()
            if ns["is_body"](n)
            and not ns["ancestor_matching"](
                n, ns["is_body"], container
            )
        ]
        print("Body count:", len(bodies))
        for number, body in enumerate(bodies, 1):
            print(
                f"  Body {number}:",
                json.dumps(" ".join(body.text().split())[:450])
            )
            node = body
            for depth in range(3):
                if node is None or node is container:
                    break
                print("   ", depth, json.dumps({
                    k: v[:240] for k, v in node.attrs.items()
                    if k in {"class", "style", "hidden", "aria-hidden"}
                    or k.startswith("data-")
                }))
                node = node.parent

        if not bodies:
            print("Container text:", json.dumps(
                " ".join(container.text().split())[:300]
            ))
            print("Images:", json.dumps([
                n.attrs.get("alt", "")
                for n in container.walk() if n.tag == "img"
            ]))
