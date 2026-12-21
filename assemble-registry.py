import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

# Later passes supersede earlier ones for the same source blob.
passes = [
    ("explicit", Path("derived/explicit-corpus-20261221T203807453815Z")),
    ("legacy", Path("derived/legacy-corpus-20261221T204138472110Z")),
    ("provider", Path("derived/provider-corpus-20261221T204900437154Z")),
    ("turn_container", Path("derived/turn-container-corpus-20261221T205646832111Z")),
    ('labelled_text', Path('derived/labelled-text-corpus-20261221T210643280445Z')),
    ('bold_text', Path('derived/bold-text-corpus-20261221T211030450884Z')),
    ('google_poe', Path('derived/google-poe-corpus-20261221T211652677528Z')),
    ('copilot', Path('derived/copilot-corpus-20261221T212113687185Z')),
    ('deepseek_chatpdf', Path('derived/deepseek-chatpdf-corpus-20261221T212352698141Z')),
    ('perplexity', Path('derived/perplexity-corpus-20261221T212738193949Z')),
    ('aistudio', Path('derived/aistudio-corpus-20261221T213015378777Z')),
]

def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as error:
                    raise SystemExit(f"{path}:{number}: {error}")

selected = {}
superseded = []
for method, folder in passes:
    for record in read_jsonl(folder / "manifest.jsonl"):
        if record["status"] != "extracted":
            raise SystemExit(
                f"Resolve extraction error before assembly: {record}"
            )
        sha = record.get("source_family") or record.get("git_blob_sha")
        if not sha:
            raise SystemExit("Manifest record has no source identifier")
        if sha in selected:
            superseded.append({
                "source_family": sha,
                "previous": selected[sha]["output_file"],
                "replacement": record["output_file"],
            })
        selected[sha] = {**record, "selected_pass": method}

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"corpus-registry-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()
methods = Counter()
source_paths = set()
owners = {}

with (out / "registry.jsonl").open("x", encoding="utf-8") as stream:
    for sha, record in sorted(selected.items()):
        target = Path(record["output_file"])
        roles = Counter()
        flags = Counter()
        turns = 0

        for turn in read_jsonl(target):
            turns += 1
            if turn["source_family"] != sha:
                raise SystemExit(f"Source identifier mismatch: {target}")
            if turn["turn"] != turns:
                raise SystemExit(f"Turn numbering mismatch: {target}")
            roles[turn["role"]] += 1
            flags.update(turn.get("review_flags", []))

        if turns != record["turns"]:
            raise SystemExit(f"Turn count mismatch: {target}")

        for source in record["sources"]:
            if source in owners and owners[source] != sha:
                raise SystemExit(f"Conflicting source mapping: {source}")
            owners[source] = sha
            source_paths.add(source)

        entry = {
            "source_family": sha,
            "sources": record["sources"],
            "selected_pass": record["selected_pass"],
            "turns_file": str(target),
            "turns_file_sha256": hashlib.sha256(
                target.read_bytes()
            ).hexdigest(),
            "turns": turns,
            "roles": dict(roles),
            "document_flags": record.get("flags", []),
            "turn_flag_counts": dict(flags),
            "status": "candidate_extraction",
        }
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        totals.update(roles)
        methods[record["selected_pass"]] += 1

summary = {
    "source_families": len(selected),
    "source_paths": len(source_paths),
    "turns": sum(totals.values()),
    "roles": dict(totals),
    "selected_passes": dict(methods),
    "superseded_extractions": len(superseded),
}
(out / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)
(out / "superseded.json").write_text(
    json.dumps(superseded, indent=2), encoding="utf-8"
)

print(json.dumps(summary, indent=2))
print(f"\nSaved: {out}")
