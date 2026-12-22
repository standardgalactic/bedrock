import json
import re
import sqlite3
from pathlib import Path

PROBES = {
    "Morphogenesis": "morphogen*",
    "Mortal computation": (
        '"mortal computation" OR "mortal computing" OR "mortal computers"'
    ),
    "Semantic space": '"semantic space"',
}

pointer = Path("indexes/latest-fts.txt")
index = Path(pointer.read_text(encoding="utf-8").strip())
connection = sqlite3.connect(
    index.resolve().as_uri() + "?mode=ro", uri=True
)
connection.row_factory = sqlite3.Row

output = Path("reports/concept-chronology")
output.mkdir(parents=True, exist_ok=True)
results = []

def escape(text):
    return str(text).replace("|", "\\|").replace("\n", " ")

try:
    for concept, query in PROBES.items():
        matches = connection.execute("""
            SELECT d.title, d.sources, d.snapshot_dates,
                   p.source_family, p.role, p.turn, p.part,
                   p.extraction_file, p.review_flags, p.text,
                   snippet(passage_fts, 0, '[', ']', ' … ', 45) AS excerpt
            FROM passage_fts
            JOIN passages p ON p.id = passage_fts.rowid
            JOIN documents d ON d.source_family = p.source_family
            WHERE passage_fts MATCH ?
        """, (query,)).fetchall()

        evidence = []
        for row in matches:
            dates = json.loads(row["snapshot_dates"])
            evidence.append({
                "title": row["title"],
                "sources": json.loads(row["sources"]),
                "snapshot_dates": dates,
                "source_family": row["source_family"],
                "role": row["role"],
                "turn": row["turn"],
                "part": row["part"],
                "extraction_file": row["extraction_file"],
                "review_flags": json.loads(row["review_flags"]),
                "text": row["text"],
                "excerpt": re.sub(r"\s+", " ", row["excerpt"]).strip(),
                "sort_date": min(dates, key=lambda d: d[:19]) if dates else "",
            })

        evidence.sort(key=lambda r: (
            not bool(r["sort_date"]),
            r["sort_date"][:19],
            r["sources"][0],
            r["turn"] if r["turn"] is not None else -1,
            r["part"] if r["part"] is not None else -1,
        ))

        # Keep the first matching passage from each byte-distinct export
        # in the preview. Complete matches remain in the JSON report.
        preview = []
        seen = set()
        for record in evidence:
            if record["source_family"] in seen:
                continue
            seen.add(record["source_family"])
            preview.append(record)
            if len(preview) == 10:
                break

        results.append({
            "concept": concept,
            "query": query,
            "matching_passages": len(evidence),
            "matching_source_families": len({
                r["source_family"] for r in evidence
            }),
            "preview": preview,
            "evidence": evidence,
        })
finally:
    connection.close()

report = {
    "index": str(index),
    "method": "literal_fts_queries_ordered_by_recorded_local_snapshot",
    "limitations": (
        "Snapshot order is not idea-origin chronology. Matching source "
        "families are exports, not independent conversations. Prompt text "
        "may be quoted material. Lexical matches require substantive review."
    ),
    "results": results,
}
target = output / "evidence.json"
target.write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

markdown = output / "preview.md"
with markdown.open("w", encoding="utf-8") as stream:
    stream.write(
        "# Exploratory concept chronology\n\n"
        + report["limitations"] + "\n\n"
    )
    for result in results:
        heading = (
            f"## {result['concept']}\n\n"
            f"Query: `{result['query']}`. "
            f"{result['matching_passages']} matching passages across "
            f"{result['matching_source_families']} byte-distinct exports.\n\n"
        )
        stream.write(heading)
        print(heading.strip())
        stream.write("| Snapshot | Title and role | Excerpt |\n")
        stream.write("| --- | --- | --- |\n")
        for record in result["preview"]:
            date = record["sort_date"] or "Unknown"
            label = (
                f"{record['title']} · {record['role']} "
                f"turn {record['turn']}"
            )
            stream.write(
                "| " + " | ".join(map(escape, (
                    date, label, record["excerpt"]
                ))) + " |\n"
            )
            print(f"\n{date} | {label}\n  {record['excerpt']}")
        stream.write("\n")
        print()

print("Saved:", target)
print("Saved:", markdown)
