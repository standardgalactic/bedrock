import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SEED = "bedrock-topic-expansion-v1"

index = Path(
    Path("indexes/latest-fts.txt").read_text(encoding="utf-8").strip()
)
connection = sqlite3.connect(
    index.resolve().as_uri() + "?mode=ro", uri=True
)
connection.row_factory = sqlite3.Row

buckets = {}
try:
    for row in connection.execute("""
        SELECT p.*, d.title, d.sources, d.snapshot_dates
        FROM passages p
        JOIN documents d ON d.source_family = p.source_family
        WHERE p.role IN ('prompt', 'response')
          AND length(trim(p.text)) > 0
    """):
        record = dict(row)
        size = len(record["text"])
        band = "short" if size < 80 else "medium" if size <= 2000 else "long"
        record["length_band"] = band
        record["characters"] = size
        for field in ("sources", "snapshot_dates", "review_flags"):
            record[field] = json.loads(record[field])
        key = (record["role"], band)
        buckets.setdefault(key, []).append(record)
finally:
    connection.close()

def selection_key(record):
    identity = (
        f"{SEED}:{record['source_family']}:"
        f"{record['turn']}:{record['part']}:{record['role']}"
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()

selected = []
seen_sources = set()
excluded_samples = sorted(
    Path("reports").glob("categorization-sample-*/sample.json")
) + sorted(
    Path("reports").glob("activity-heldout-sample-*/sample.json")
)
for previous_path in excluded_samples:
    previous = json.loads(previous_path.read_text(encoding="utf-8"))
    seen_sources.update(
        record["source_family"] for record in previous["records"]
    )
counts = {}

for role in ("prompt", "response"):
    for band in ("short", "medium", "long"):
        key = (role, band)
        count = 0
        for record in sorted(buckets.get(key, []), key=selection_key):
            if record["source_family"] in seen_sources:
                continue
            seen_sources.add(record["source_family"])
            record["sample_id"] = f"C{len(selected) + 1:03d}"
            selected.append(record)
            count += 1
            if count == 20:
                break
        counts[f"{role}_{band}"] = count

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"topic-expansion-sample-{stamp}"
output.mkdir(parents=True, exist_ok=False)

report = {
    "index": str(index),
    "seed": SEED,
    "selection": (
        "Twenty per role and length band; earlier sample source blobs excluded. "
        "Stratified development sample, not population-representative."
    ),
    "counts": counts,
    "records": selected,
}
(output / "sample.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

with (output / "preview.txt").open("w", encoding="utf-8") as stream:
    for record in selected:
        heading = (
            f"{record['sample_id']} | {record['role']} | "
            f"{record['length_band']} | {record['characters']} characters\n"
            f"{record['title']} | turn {record['turn']} "
            f"| part {record['part']}\n"
            f"Source: {', '.join(record['sources'])}\n"
        )
        preview = record["text"][:1000]
        if len(record["text"]) > 1000:
            preview += "\n[Preview shortened; complete text in sample.json]"
        stream.write(heading + "\n" + preview + "\n\n")
        print(heading + "\n" + preview + "\n")

print("Counts:", json.dumps(counts))
print("Saved:", output)
