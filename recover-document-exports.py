import ast
import hashlib
import json
import re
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

wanted = {
    "stack/Introduction to Null Wave Algebra.mhtml": "generated_course_page",
    "stack/sedFG5W2n.mhtml": "flattened_conversation_text",
}
survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")
commit = Path("source-commit.txt").read_text().strip()
acquisition = {
    r["source"]: r
    for r in rows(Path("raw/academizer") / commit / "manifest.jsonl")
}

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"recovered-documents-{run}"
out.mkdir(parents=True, exist_ok=False)
recovered = []

for record in rows(survey):
    name = record["source"]
    if name not in wanted:
        continue
    raw = Path(record["local_source"]).read_bytes()
    sha = record["git_blob_sha"]
    actual = hashlib.sha1(
        f"blob {len(raw)}\0".encode("ascii") + raw
    ).hexdigest()
    if actual != sha:
        raise SystemExit("Source hash mismatch: " + name)

    msg = BytesParser(policy=policy.default).parsebytes(raw)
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
        raise SystemExit("No primary text part: " + name)

    decoded = (part.get_payload(decode=True) or b"").decode(record["charset"])
    flags = []
    if wanted[name] == "generated_course_page":
        parser = ns["Tree"]()
        parser.feed(decoded)
        mains = [n for n in parser.root.walk() if n.tag == "main"]
        bodies = [n for n in parser.root.walk() if n.tag == "body"]
        root = mains[0] if mains else bodies[0] if bodies else parser.root
        text = root.text().strip()
        flags.append("page_text_may_include_interface_material")
    else:
        # This part has lost its HTML structure. Preserve the text directly.
        text = decoded
        flags.append("speaker_boundaries_unresolved")

    proposed_title = None
    evidence = None
    match = re.search(
        r'I guess I ended up titling the conversation\s+["“]([^"”]+)["”]',
        text
    )
    if match:
        proposed_title = match.group(1)
        evidence = {
            "quote": match.group(),
            "decoded_text_span": [match.start(), match.end()],
        }

    document = {
        "source": name,
        "source_family": sha,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "record_kind": wanted[name],
        "original_filename_title": acquisition[name]["filename_title"],
        "snapshot_date": acquisition[name].get("snapshot_date"),
        "conversation_date": None,
        "proposed_title": proposed_title,
        "title_evidence": evidence,
        "text": text,
        "review_flags": flags,
        "status": "candidate_document_extraction",
    }
    target = out / f"{sha}.document.json"
    target.write_text(
        json.dumps(document, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    recovered.append({
        "source": name,
        "source_family": sha,
        "record_kind": wanted[name],
        "document_file": str(target),
    })
    print(name)
    print(f"  {len(text):,} characters | {wanted[name]}")
    print("  Proposed title:", proposed_title)

if len(recovered) != len(wanted):
    raise SystemExit("Not all requested documents were recovered.")

with (out / "manifest.jsonl").open("x", encoding="utf-8") as stream:
    for record in recovered:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")

print(f"\nSaved: {out}")
