import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from email import policy
from email.parser import BytesHeaderParser
from pathlib import Path
from urllib.parse import urlsplit

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

commit = Path("source-commit.txt").read_text().strip()
sources = rows(Path("raw/academizer") / commit / "manifest.jsonl")
catalog_path = sorted(
    Path("derived").glob("archive-catalog-*/catalog.jsonl"), reverse=True
)[0]
catalog = {r["source"]: r for r in rows(catalog_path)}

uuid = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
conversation = re.compile(r"/(?:c|chat)/(" + uuid + r")(?:/|$)", re.I)
shared = re.compile(r"/share/(" + uuid + r")(?:/|$)", re.I)

groups = defaultdict(list)
header_cache = {}
unresolved = []

for record in sources:
    sha = record["git_blob_sha"]
    if sha not in header_cache:
        with Path(record["local_source"]).open("rb") as stream:
            header = BytesHeaderParser(policy=policy.default).parsebytes(
                stream.read(65536)
            )
        header_cache[sha] = str(header.get("Snapshot-Content-Location", ""))

    parsed = urlsplit(header_cache[sha])
    if parsed.hostname not in {"chat.openai.com", "chatgpt.com"}:
        continue

    match = conversation.search(parsed.path)
    kind = "conversation"
    if match is None:
        match = shared.search(parsed.path)
        kind = "shared_export"
    if match is None:
        unresolved.append(record["source"])
        continue

    key = f"chatgpt:{kind}:{match.group(1).lower()}"
    metadata = catalog[record["source"]]
    groups[key].append({
        "source": record["source"],
        "source_family": sha,
        "snapshot_date": record.get("snapshot_date"),
        "display_title": metadata.get("display_title") or metadata["working_title"],
        "record_kind": metadata["record_kind"],
        "turns_file": metadata.get("turns_file"),
        "document_file": metadata.get("document_file"),
        "locator_host": parsed.hostname,
        "locator_path": parsed.path,
    })

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("reports") / f"conversation-groups-{stamp}"
out.mkdir(parents=True, exist_ok=False)

multiple = []
with (out / "groups.jsonl").open("x", encoding="utf-8") as stream:
    for key, members in sorted(groups.items()):
        blobs = {m["source_family"] for m in members}
        dates = {m["snapshot_date"] for m in members}
        record = {
            "conversation_key": key,
            "grouping_basis": "recognised_provider_conversation_identifier",
            "members": members,
            "distinct_blobs": len(blobs),
            "same_recorded_snapshot": len(dates) == 1 and None not in dates,
        }
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        if len(blobs) > 1:
            multiple.append(record)

summary = {
    "recognised_chatgpt_conversation_groups": len(groups),
    "groups_with_multiple_distinct_blobs": len(multiple),
    "chatgpt_paths_without_supported_identifier": len(unresolved),
}
(out / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)
print(json.dumps(summary, indent=2))

for group in multiple:
    print("\nGROUP:", group["conversation_key"])
    print("Same recorded snapshot:", group["same_recorded_snapshot"])
    for member in group["members"]:
        print(
            member["source"], "|", member["snapshot_date"],
            "|", member["record_kind"]
        )

print(f"\nSaved: {out}")
