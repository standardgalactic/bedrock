import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

commit = Path("source-commit.txt").read_text().strip()
sources = rows(Path("raw/academizer") / commit / "manifest.jsonl")
layouts = {
    r["source"]: r
    for r in rows(Path(
        "reports/layout-survey-20261221T203421694308Z/layouts.jsonl"
    ))
}

registries = sorted(
    Path("derived").glob("corpus-registry-*/registry.jsonl"),
    reverse=True
)
if not registries:
    raise SystemExit("No corpus registry found.")
registry_path = registries[0]
registry = rows(registry_path)
if not any(r["selected_pass"] == "deepseek_chatpdf" for r in registry):
    raise SystemExit("Latest registry lacks the DeepSeek/ChatPDF pass.")

covered = {}
for record in registry:
    for source in record["sources"]:
        if source in covered:
            raise SystemExit("Duplicate registry source mapping: " + source)
        covered[source] = record

# Content types supported by the previews already inspected.
reviewed = {
    "stack/LICENSE.mhtml": "license",
    "stack/topic-list.mhtml": "topic_list",
    "stack/index.mhtml": "composite_index_and_fragments",
    "stack/exit.mhtml": "terminal_model_session",
    "stack/Rendezvous With Llama.mhtml": "notebook_and_model_transcript",
    "stack/first-chat-with-vicuna.mhtml": "unlabelled_model_transcript",
    "stack/Explain these model-free methods.mhtml": "mixed_text_document",
}

# These are hypotheses requiring content inspection.
candidates = {
    "stack/poe-chat-list.mhtml": "navigation_candidate",
    "stack/gemini-activity.mhtml": "activity_export_candidate",
}

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"archive-catalog-{run}"
out.mkdir(parents=True, exist_ok=False)
catalog = []
document_exports = {}
document_manifest = Path(
    "derived/recovered-documents-20261221T213615522059Z/manifest.jsonl"
)
for entry in rows(document_manifest):
    document_path = Path(entry["document_file"])
    document = json.loads(document_path.read_text(encoding="utf-8"))
    if (
        document["source"] != entry["source"]
        or document["source_family"] != entry["source_family"]
    ):
        raise SystemExit("Document manifest identity mismatch.")
    if entry["source"] in document_exports:
        raise SystemExit("Duplicate document source.")
    document_exports[entry["source"]] = {
        "source_family": entry["source_family"],
        "record_kind": document["record_kind"],
        "document_file": str(document_path),
        "proposed_title": document.get("proposed_title"),
        "title_evidence": document.get("title_evidence"),
        "review_flags": document.get("review_flags", []),
    }

for source in sources:
    name = source["source"]
    layout = layouts.get(name, {})
    extraction = covered.get(name)
    document_info = document_exports.get(name)
    if document_info and document_info["source_family"] != source["git_blob_sha"]:
        raise SystemExit("Document/source identity mismatch: " + name)

    if extraction:
        if extraction["source_family"] != source["git_blob_sha"]:
            raise SystemExit("Source identity mismatch: " + name)
        kind = "conversation_candidate"
        basis = "selected_structural_extraction"
    elif source["bytes"] == 0:
        kind, basis = "empty_source", "verified_zero_bytes"
    elif document_info:
        kind = document_info["record_kind"]
        basis = "candidate_document_extraction"
    elif name in reviewed:
        kind, basis = reviewed[name], "reviewed_content_preview"
    elif name in candidates:
        kind, basis = candidates[name], "unconfirmed_export_type"
    else:
        kind, basis = "unsupported_export", "layout_not_yet_supported"

    catalog.append({
        "source": name,
        "source_family": source["git_blob_sha"],
        "source_sha256": source["sha256"],
        "local_source": source["local_source"],
        "bytes": source["bytes"],
        "working_title": source["filename_title"],
        "saved_page_title": source.get("saved_page_title"),
        "snapshot_date": source.get("snapshot_date"),
        "snapshot_timezone_known": source.get("snapshot_timezone_known"),
        "conversation_date": None,
        "host": layout.get("host"),
        "record_kind": kind,
        "classification_basis": basis,
        "conversation_registry_member": extraction is not None,
        "document_file": (
            document_info["document_file"] if document_info else None
        ),
        "proposed_title": (
            document_info["proposed_title"] if document_info else None
        ),
        "title_evidence": (
            document_info["title_evidence"] if document_info else None
        ),
        "document_review_flags": (
            document_info["review_flags"] if document_info else []
        ),
        "turns_file": extraction["turns_file"] if extraction else None,
        "selected_pass": extraction["selected_pass"] if extraction else None,
    })

from title_overrides import apply_title_overrides
catalog = apply_title_overrides(catalog)

if len(catalog) != len({r["source"] for r in catalog}):
    raise SystemExit("Duplicate source paths in acquisition manifest.")
if set(covered) - {r["source"] for r in catalog}:
    raise SystemExit("Registry contains sources absent from acquisition manifest.")

with (out / "catalog.jsonl").open("x", encoding="utf-8") as stream:
    for record in catalog:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")

summary = {
    "source_paths": len(catalog),
    "distinct_source_blobs": len({r["source_family"] for r in catalog}),
    "conversation_source_paths": len(covered),
    "other_source_paths": len(catalog)-len(covered),
    "record_kinds": dict(Counter(r["record_kind"] for r in catalog)),
    "registry": str(registry_path),
}
(out / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)

print(json.dumps(summary, indent=2))
print("\nOUTSIDE THE CONVERSATION REGISTRY")
for record in sorted(catalog, key=lambda r: r["source"]):
    if not record["conversation_registry_member"]:
        print(record["record_kind"], "|", json.dumps(record["source"]))
print(f"\nSaved: {out}")
