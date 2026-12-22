import argparse
import hashlib
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def build():
    catalogs = sorted(
        Path("derived").glob("archive-catalog-*/catalog.jsonl"),
        reverse=True
    )
    if not catalogs:
        raise SystemExit("No archive catalogue found.")
    catalog_path = catalogs[0]
    catalog = rows(catalog_path)

    if Path("title_overrides.py").exists():
        from title_overrides import apply_title_overrides
        catalog = apply_title_overrides(catalog)

    summary = json.loads(
        (catalog_path.parent / "summary.json").read_text(encoding="utf-8")
    )
    registry = rows(Path(summary["registry"]))
    aliases = {}
    for record in catalog:
        aliases.setdefault(record["source_family"], []).append(record)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = Path("indexes")
    directory.mkdir(exist_ok=True)
    target = directory / f"bedrock-fts-{stamp}.sqlite"

    # Check FTS5 support before creating the persistent index.
    with sqlite3.connect(":memory:") as test:
        test.execute("CREATE VIRTUAL TABLE check_fts USING fts5(text)")

    connection = sqlite3.connect(target)
    connection.executescript("""
        CREATE TABLE documents (
            source_family TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            sources TEXT NOT NULL,
            snapshot_dates TEXT NOT NULL
        );
        CREATE TABLE passages (
            id INTEGER PRIMARY KEY,
            source_family TEXT NOT NULL,
            role TEXT NOT NULL,
            turn INTEGER,
            part INTEGER,
            extraction_file TEXT NOT NULL,
            review_flags TEXT NOT NULL,
            text TEXT NOT NULL
        );
        CREATE VIRTUAL TABLE passage_fts USING fts5(
            text,
            content='passages',
            content_rowid='id',
            tokenize='unicode61'
        );
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
    """)

    inserted_documents = set()
    passage_count = 0
    turn_count = 0

    def add_document(sha):
        if sha in inserted_documents:
            return
        records = sorted(aliases[sha], key=lambda r: (
            not r["source"].startswith("stack/"), r["source"]
        ))
        first = records[0]
        title = first.get("display_title") or first["working_title"]
        dates = sorted({
            r["snapshot_date"] for r in records if r.get("snapshot_date")
        })
        connection.execute(
            "INSERT INTO documents VALUES (?, ?, ?, ?)",
            (
                sha, title,
                json.dumps([r["source"] for r in records], ensure_ascii=False),
                json.dumps(dates),
            )
        )
        inserted_documents.add(sha)

    def add_passage(sha, role, turn, part, path, flags, text):
        nonlocal passage_count
        connection.execute(
            """INSERT INTO passages
               (source_family, role, turn, part, extraction_file,
                review_flags, text) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (sha, role, turn, part, str(path), json.dumps(flags), text)
        )
        passage_count += 1

    try:
        for number, record in enumerate(registry, 1):
            sha = record["source_family"]
            path = Path(record["turns_file"])
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != record["turns_file_sha256"]:
                raise ValueError("Extraction hash mismatch: " + str(path))

            add_document(sha)
            for line in io.StringIO(raw.decode("utf-8")):
                if not line.strip():
                    continue
                turn = json.loads(line)
                if turn["source_family"] != sha:
                    raise ValueError("Turn source identity mismatch")
                segments = turn.get("body_segments") or [{
                    "part": 1, "text": turn["text"]
                }]
                for segment in segments:
                    add_passage(
                        sha, turn["role"], turn["turn"], segment["part"],
                        path, turn.get("review_flags", []), segment["text"]
                    )
                turn_count += 1

            if number % 100 == 0 or number == len(registry):
                print(
                    f"{number}/{len(registry)} conversation sources read",
                    flush=True
                )

        # Add recovered documents without inventing conversation roles.
        for sha, records in aliases.items():
            if sha in inserted_documents:
                continue
            record = next(
                (r for r in records if r.get("document_file")), None
            )
            if record is None:
                continue
            path = Path(record["document_file"])
            document = json.loads(path.read_text(encoding="utf-8"))
            if document["source_family"] != sha:
                raise ValueError("Document source identity mismatch")
            add_document(sha)
            add_passage(
                sha, "document", None, None, path,
                document.get("review_flags", []), document["text"]
            )

        print("Building full-text index…", flush=True)
        connection.execute(
            "INSERT INTO passage_fts(passage_fts) VALUES ('rebuild')"
        )
        for key, value in {
            "catalog": str(catalog_path),
            "registry": summary["registry"],
            "conversation_turns": turn_count,
            "indexed_passages": passage_count,
            "indexed_source_families": len(inserted_documents),
        }.items():
            connection.execute(
                "INSERT INTO metadata VALUES (?, ?)",
                (key, json.dumps(value))
            )
        connection.commit()
    finally:
        connection.close()

    # Publish the pointer only after a successful build.
    pointer = directory / "latest-fts.txt"
    temporary = directory / "latest-fts.tmp"
    temporary.write_text(str(target), encoding="utf-8")
    temporary.replace(pointer)
    print(
        f"Indexed {turn_count} conversation turns in "
        f"{passage_count} searchable records."
    )
    print("Saved:", target)

def search(query, role, limit):
    pointer = Path("indexes/latest-fts.txt")
    if not pointer.exists():
        raise SystemExit("Build an index first: python3 bedrock_search.py build")
    path = Path(pointer.read_text(encoding="utf-8").strip())
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    sql = """
        SELECT d.title, d.sources, d.snapshot_dates,
               p.role, p.turn, p.part, p.review_flags,
               snippet(passage_fts, 0, '[', ']', ' … ', 28)
        FROM passage_fts
        JOIN passages p ON p.id = passage_fts.rowid
        JOIN documents d ON d.source_family = p.source_family
        WHERE passage_fts MATCH ?
    """
    parameters = [query]
    if role:
        sql += " AND p.role = ?"
        parameters.append(role)
    sql += " ORDER BY bm25(passage_fts), p.id LIMIT ?"
    parameters.append(limit)

    try:
        matches = connection.execute(sql, parameters).fetchall()
        for title, sources, dates, speaker, turn, part, flags, excerpt in matches:
            print("\n" + title)
            print(f"  {speaker} | turn {turn} | part {part}")
            print("  Source:", ", ".join(json.loads(sources)))
            print("  Snapshot:", ", ".join(json.loads(dates)) or "unknown")
            if json.loads(flags):
                print("  Review flags:", ", ".join(json.loads(flags)))
            print("  " + " ".join(excerpt.split()))
        print(f"\nReturned {len(matches)} result(s).")
    except sqlite3.OperationalError as error:
        raise SystemExit("Search error: " + str(error))
    finally:
        connection.close()

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
commands.add_parser("build")
search_parser = commands.add_parser("search")
search_parser.add_argument("query")
search_parser.add_argument(
    "--role", choices=["prompt", "response", "unknown", "document"]
)
search_parser.add_argument("--limit", type=int, default=10)
args = parser.parse_args()

if args.command == "build":
    build()
else:
    if not 1 <= args.limit <= 100:
        raise SystemExit("Limit must be between 1 and 100.")
    search(args.query, args.role, args.limit)
