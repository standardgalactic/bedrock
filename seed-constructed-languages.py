import hashlib
import json
import sqlite3
from pathlib import Path

specifications = [
    (
        "stack/Zero-Yield Xerography.mhtml", 17, "prompt", True,
        "Explicitly introduces a constructed language being developed.",
    ),
    (
        "stack/Introduction to Lojban.mhtml", 15, "prompt", True,
        "Asks about the rationale behind several constructed languages.",
    ),
    (
        "stack/Lambiscopolix Whispers.mhtml", 1, "prompt", True,
        "Requests a poem in a named constructed language.",
    ),
    (
        "stack/Model tests reasoning effectiveness.mhtml", 113,
        "prompt", False,
        "Mentions Esperanto to deny that it was the discussion topic.",
    ),
]

index = Path(
    Path("indexes/latest-fts.txt").read_text(encoding="utf-8").strip()
)
connection = sqlite3.connect(
    index.resolve().as_uri() + "?mode=ro", uri=True
)
connection.row_factory = sqlite3.Row
cases = []

try:
    for source, turn, role, relevant, rationale in specifications:
        candidates = connection.execute("""
            SELECT p.*, d.sources, d.title, d.snapshot_dates
            FROM passages p
            JOIN documents d ON d.source_family = p.source_family
            WHERE p.turn = ? AND p.role = ?
        """, (turn, role)).fetchall()
        matches = [
            row for row in candidates
            if source in json.loads(row["sources"])
        ]
        if len(matches) != 1:
            raise SystemExit(
                f"Expected one passage for {source}, turn {turn}; "
                f"found {len(matches)}. Nothing written."
            )
        row = matches[0]
        cases.append({
            "source": source,
            "source_family": row["source_family"],
            "turn": turn,
            "part": row["part"],
            "role": role,
            "text": row["text"],
            "text_sha256": hashlib.sha256(
                row["text"].encode("utf-8")
            ).hexdigest(),
            "relevant": relevant,
            "rationale": rationale,
            "review_status": "assistant_reviewed_provisional",
        })
finally:
    connection.close()

fixture = {
    "category": "constructed_languages",
    "description": (
        "Design, rationale, grammar, vocabulary, translation, and use "
        "of deliberately constructed human languages."
    ),
    "scope": "passage_relevance",
    "boundary": (
        "Natural-language discussion, programming languages, generic "
        "language-model discussion, and incidental or denied mentions "
        "do not alone establish membership."
    ),
    "evaluation_status": (
        "Selected development examples, not held-out evaluation."
    ),
    "cases": cases,
}
target = Path("tests/fixtures/constructed-languages-v1.json")
target.parent.mkdir(parents=True, exist_ok=True)
payload = json.dumps(fixture, ensure_ascii=False, indent=2) + "\n"
if target.exists() and target.read_text(encoding="utf-8") != payload:
    raise SystemExit("Existing fixture differs; refusing to overwrite.")
target.write_text(payload, encoding="utf-8")

for case in cases:
    label = "relevant" if case["relevant"] else "incidental_or_denied"
    print(f"{label} | {case['source']} | turn {case['turn']}")
print("Saved:", target)
