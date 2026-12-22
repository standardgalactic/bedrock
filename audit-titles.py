import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

CATALOG = Path(
    "derived/archive-catalog-20261221T213735345750Z/catalog.jsonl"
)

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def normalize(title):
    return " ".join(unicodedata.normalize("NFC", title).casefold().split())

GENERIC = {
    "deepseek", "deepseek - into the unknown",
    "chatgpt", "chatgpt - nuspeak translator",
    "gemini", "google gemini", "bard", "poe", "claude",
    "new chat", "new conversation", "untitled", "chat", "conversation",
}

def problems(title, filename=False):
    result = []
    if not title or not title.strip():
        return ["missing_title"]
    if normalize(title) in GENERIC:
        result.append("generic_interface_title")
    if len(title) > 256:
        result.append("oversized_title")
    if any(ord(char) < 32 for char in title):
        result.append("control_characters")
    if "=?" in title or "?=" in title:
        result.append("residual_encoded_header")
    if filename and re.fullmatch(r"sed[A-Za-z0-9]{4,}", title):
        result.append("temporary_filename")
    return result

catalog = rows(CATALOG)
families = defaultdict(list)
for record in catalog:
    families[record["source_family"]].append(record)

filename_groups = defaultdict(set)
header_groups = defaultdict(set)
primary = {}

for sha, aliases in families.items():
    # Prefer a usable filename and the main stack directory.
    aliases.sort(key=lambda r: (
        bool(problems(Path(r["source"]).stem, filename=True)),
        not r["source"].startswith("stack/"),
        r["source"],
    ))
    primary[sha] = aliases[0]
    for record in aliases:
        filename_groups[normalize(Path(record["source"]).stem)].add(sha)
        header = record.get("saved_page_title")
        if header and len(header) <= 256:
            header_groups[normalize(header)].add(sha)

filename_collisions = {
    title: sorted(ids)
    for title, ids in filename_groups.items() if len(ids) > 1
}
header_collisions = {
    title: sorted(ids)
    for title, ids in header_groups.items() if len(ids) > 1
}

audit = []
for sha, record in sorted(primary.items()):
    filename_title = Path(record["source"]).stem
    header = record.get("saved_page_title")
    filename_issues = problems(filename_title, filename=True)
    header_issues = problems(header) if header else []

    if header and normalize(header) in header_collisions:
        header_issues.append("shared_saved_page_title")

    internal = record.get("proposed_title")
    internal_evidence = record.get("title_evidence")

    if filename_issues:
        if internal and internal_evidence:
            action = "review_existing_internal_title"
            candidate = internal
        elif header and not header_issues:
            action = "review_saved_page_title"
            candidate = header
        else:
            action = "needs_content_title_recovery"
            candidate = None
    elif normalize(filename_title) in filename_collisions:
        action = "review_filename_collision"
        candidate = None
    elif header_issues:
        action = "keep_filename_ignore_problematic_header"
        candidate = None
    else:
        action = "keep_original_title"
        candidate = None

    audit.append({
        "source_family": sha,
        "sources": sorted(r["source"] for r in families[sha]),
        "record_kind": record["record_kind"],
        "filename_title": filename_title,
        "saved_page_title": header,
        "filename_issues": filename_issues,
        "header_issues": header_issues,
        "action": action,
        "candidate_title": candidate,
        "internal_title_evidence": internal_evidence,
        "review_status": "not_automatically_applied",
    })

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"title-audit-{stamp}"
out.mkdir(parents=True, exist_ok=False)

with (out / "audit.jsonl").open("x", encoding="utf-8") as stream:
    for record in audit:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")

summary = {
    "source_paths": len(catalog),
    "source_families": len(families),
    "actions": dict(Counter(r["action"] for r in audit)),
    "filename_collision_groups": len(filename_collisions),
    "saved_page_title_collision_groups": len(header_collisions),
}
(out / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)
(out / "collisions.json").write_text(
    json.dumps({
        "filenames": filename_collisions,
        "saved_page_titles": header_collisions,
    }, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print(json.dumps(summary, indent=2))
print("\nTITLE RECOVERY OR COLLISION REVIEW")
for record in audit:
    if record["action"] in {
        "keep_original_title", "keep_filename_ignore_problematic_header"
    }:
        continue
    print("\nSources:", json.dumps(record["sources"]))
    print("Original:", json.dumps(record["filename_title"]))
    print("Action:", record["action"])
    print("Issues:", record["filename_issues"])
    if record["candidate_title"]:
        print("Existing candidate:", record["candidate_title"])

print("\nPROBLEMATIC HEADERS WITH USABLE FILENAMES")
examples = [
    r for r in audit
    if r["action"] == "keep_filename_ignore_problematic_header"
]
for record in examples[:12]:
    print(
        json.dumps(record["filename_title"]), "|",
        ", ".join(record["header_issues"])
    )
if len(examples) > 12:
    print(f"... {len(examples)-12} further records in audit.jsonl")

print(f"\nSaved: {out}")
