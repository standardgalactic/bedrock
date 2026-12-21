import argparse
import ast
import json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("name")
parser.add_argument("folder", type=Path)
args = parser.parse_args()

manifest = args.folder / "manifest.jsonl"
with manifest.open(encoding="utf-8") as stream:
    records = [json.loads(line) for line in stream if line.strip()]
if not records or any(r.get("status") != "extracted" for r in records):
    raise SystemExit("Pass is empty or contains extraction errors; nothing changed.")
for record in records:
    if not Path(record["output_file"]).is_file():
        raise SystemExit(f'Missing output: {record["output_file"]}')

path = Path("assemble-registry.py")
text = path.read_text(encoding="utf-8")
module = ast.parse(text)
assignment = next(
    n for n in module.body
    if isinstance(n, ast.Assign)
    and any(isinstance(t, ast.Name) and t.id == "passes" for t in n.targets)
)
if not isinstance(assignment.value, ast.List):
    raise SystemExit("Unexpected passes configuration.")

entries = [
    n for n in assignment.value.elts
    if isinstance(n, ast.Tuple) and n.elts
    and isinstance(n.elts[0], ast.Constant)
    and n.elts[0].value == args.name
]
replacement = f"({args.name!r}, Path({str(args.folder)!r}))"

if len(entries) > 1:
    raise SystemExit("Duplicate pass entries; nothing changed.")
if entries:
    old = ast.get_source_segment(text, entries[0])
    if text.count(old) != 1:
        raise SystemExit("Ambiguous replacement; nothing changed.")
    text = text.replace(old, replacement, 1)
else:
    lines = text.splitlines(keepends=True)
    lines.insert(assignment.value.end_lineno - 1, f"    {replacement},\n")
    text = "".join(lines)

compile(text, str(path), "exec")
path.write_text(text, encoding="utf-8")
print(f"Registered {args.name}: {args.folder}")
