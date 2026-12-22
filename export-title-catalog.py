import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

catalogs = sorted(
    Path("derived").glob("archive-catalog-*/catalog.jsonl")
)
if not catalogs:
    raise SystemExit("No archive catalogue found.")

catalog_path = catalogs[-1]
raw = catalog_path.read_bytes()
with catalog_path.open(encoding="utf-8") as stream:
    records = [json.loads(line) for line in stream if line.strip()]

if Path("title_overrides.py").exists():
    from title_overrides import apply_title_overrides
    records = apply_title_overrides(records)

records.sort(key=lambda r: (
    not bool(r.get("snapshot_date")),
    (r.get("snapshot_date") or "")[:19],
    r["source"].casefold(),
))

output = Path("docs/results")
output.mkdir(parents=True, exist_ok=True)

fields = [
    "snapshot_date", "timezone_status", "display_title",
    "original_filename_title", "source", "source_family", "record_kind",
]
table = output / "chronological-titles.tsv"
with table.open("w", encoding="utf-8", newline="") as stream:
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter="\t")
    writer.writeheader()
    for record in records:
        date = record.get("snapshot_date") or ""
        writer.writerow({
            "snapshot_date": date,
            "timezone_status": (
                "unknown_date" if not date
                else "offset_recorded"
                if record.get("snapshot_timezone_known")
                else "offset_unspecified"
            ),
            "display_title": (
                record.get("display_title")
                or record.get("working_title")
                or Path(record["source"]).stem
            ),
            "original_filename_title": (
                record.get("working_title")
                or Path(record["source"]).stem
            ),
            "source": record["source"],
            "source_family": record["source_family"],
            "record_kind": record.get("record_kind", ""),
        })

def escape(value):
    return str(value).replace("\\", "\\\\").replace(
        "|", "\\|"
    ).replace("\r", " ").replace("\n", " ")

markdown = output / "chronological-titles.md"
with markdown.open("w", encoding="utf-8") as stream:
    stream.write(
        "# Chronological archive titles\n\n"
        "One row per archived source path. Repeated exports are retained; "
        "rows are not counts of independent conversations.\n\n"
        "Dates describe saved snapshots, not conversation creation or "
        "the first appearance of an idea. Ordering uses recorded local "
        "date and time rather than a unified UTC timeline. "
        "Undated records appear last. Titles and filenames are preserved "
        "as archive data rather than endorsements of their contents.\n\n"
        "| Snapshot | Title | Source |\n"
        "| --- | --- | --- |\n"
    )
    for record in records:
        title = (
            record.get("display_title")
            or record.get("working_title")
            or Path(record["source"]).stem
        )
        stream.write(
            "| " + " | ".join(escape(value) for value in (
                record.get("snapshot_date") or "Unknown",
                title,
                record["source"],
            )) + " |\n"
        )

summary = {
    "source_revision": Path("source-commit.txt").read_text().strip(),
    "input_catalog": str(catalog_path),
    "input_catalog_sha256": hashlib.sha256(raw).hexdigest(),
    "source_paths": len(records),
    "distinct_blobs": len({r["source_family"] for r in records}),
    "dated_paths": sum(bool(r.get("snapshot_date")) for r in records),
    "record_kinds": dict(Counter(
        r.get("record_kind", "unspecified") for r in records
    )),
    "ordering": "recorded_local_datetime; undated_last",
}
(output / "title-catalog-summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

print(json.dumps(summary, indent=2))
print("Saved:", markdown)
print("Saved:", table)
