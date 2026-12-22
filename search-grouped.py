import argparse
import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("query")
parser.add_argument("--limit", type=int, default=10)
parser.add_argument(
    "--role", choices=["prompt", "response", "unknown", "document"]
)
parser.add_argument("--all-exports", action="store_true")
args = parser.parse_args()

if not 1 <= args.limit <= 100:
    parser.error("--limit must be between 1 and 100")

parent = {}


def root(value):
    parent.setdefault(value, value)
    if parent[value] != value:
        parent[value] = root(parent[value])
    return parent[value]


def join(left, right):
    parent[root(right)] = root(left)


ledger = Path("reviews/export-relationships.jsonl")
if not args.all_exports:
    if not ledger.exists():
        raise SystemExit(
            "Missing reviews/export-relationships.jsonl; "
            "run record-export-relationships.py first."
        )
    with ledger.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            event = json.loads(line)
            if (
                event.get("status") == "verified_by_recorded_comparison"
                and event.get("relation") in {
                    "identical_extracted_turn_sequences",
                    "exact_turn_prefix",
                }
            ):
                join(
                    event["left"]["source_family"],
                    event["right"]["source_family"],
                )

pointer = Path("indexes/latest-fts.txt")
if not pointer.exists():
    raise SystemExit("Build the full-text index first.")

path = Path(pointer.read_text(encoding="utf-8").strip())
connection = sqlite3.connect(
    path.resolve().as_uri() + "?mode=ro", uri=True
)
connection.row_factory = sqlite3.Row

sql = """
    SELECT p.id, p.source_family, p.role, p.turn, p.part,
           p.text, p.review_flags,
           d.title, d.sources, d.snapshot_dates,
           snippet(passage_fts, 0, '[', ']', ' … ', 28) AS excerpt
    FROM passage_fts
    JOIN passages p ON p.id = passage_fts.rowid
    JOIN documents d ON d.source_family = p.source_family
    WHERE passage_fts MATCH ?
"""
parameters = [args.query]
if args.role:
    sql += " AND p.role = ?"
    parameters.append(args.role)
sql += " ORDER BY bm25(passage_fts), p.id"

try:
    matches = connection.execute(sql, parameters).fetchall()
except sqlite3.OperationalError as error:
    raise SystemExit("Search error: " + str(error))
finally:
    connection.close()

# Number repeated occurrences within each export so repetition inside one
# export is retained rather than collapsed into a single passage.
occurrence = {}
counts = defaultdict(int)
for row in sorted(matches, key=lambda item: item["id"]):
    text = re.sub(r"\s+", " ", row["text"]).strip()
    base = (row["source_family"], row["role"], text)
    occurrence[row["id"]] = counts[base]
    counts[base] += 1

alternate_exports = set()
preference_file = Path("reviews/export-preferences.jsonl")
if preference_file.exists():
    with preference_file.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                event = json.loads(line)
                if event.get("decision") == "prefer_structured_export":
                    alternate_exports.add(event["alternate_source_family"])

groups = {}
for row in matches:
    if (
        not args.all_exports
        and row["source_family"] in alternate_exports
    ):
        continue
    text = re.sub(r"\s+", " ", row["text"]).strip()
    if args.all_exports:
        key = ("individual", row["id"])
    else:
        key = (
            root(row["source_family"]),
            row["role"],
            text,
            occurrence[row["id"]],
        )
    groups.setdefault(key, []).append(row)

selected = list(groups.values())[:args.limit]

for members in selected:
    first = members[0]
    print("\n" + first["title"])
    print(
        f"  {first['role']} | "
        f"{len(members)} saved passage record(s)"
    )

    for row in members:
        print(
            f"  Export: {row['title']} | "
            f"turn {row['turn']} | part {row['part']}"
        )
        print("    Source:", ", ".join(json.loads(row["sources"])))
        print(
            "    Snapshot:",
            ", ".join(json.loads(row["snapshot_dates"])) or "unknown",
        )
        flags = json.loads(row["review_flags"])
        if flags:
            print("    Review flags:", ", ".join(flags))

    print("  " + " ".join(first["excerpt"].split()))

print(
    f"\nReturned {len(selected)} result group(s); "
    f"{len(matches)} matching passage records before grouping."
)
