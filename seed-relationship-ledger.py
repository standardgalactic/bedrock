import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PARENT = Path("reports/semantic-pilot-v2-20261221T215000097477Z")
CURRENT = Path("reports/semantic-pilot-v3-20261221T220132298778Z")
FIXTURE = Path("tests/fixtures/retrieval-relations-v1.json")
LEDGER = Path("reviews/relationship-ledger.jsonl")

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

documents = {
    d["source_family"]: d for d in load(PARENT / "documents.json")
}
protocol = load(PARENT / "protocol.json")
registry = {
    r["source_family"]: r for r in rows(Path(protocol["registry"]))
}
turn_cache = {}

def anchor(passage):
    sha = passage["source_family"]
    document = documents[sha]
    path = Path(document["turns_file"])

    if sha not in turn_cache:
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != registry[sha]["turns_file_sha256"]:
            raise ValueError(f"Extraction changed: {path}")
        turn_cache[sha] = {t["turn"]: t for t in rows(path)}

    turn = turn_cache[sha][passage["turn"]]
    if turn["role"] != passage["role"]:
        raise ValueError("Speaker role differs from source extraction")

    segments = turn.get("body_segments") or [{
        "part": 1, "text": turn["text"]
    }]
    matches = [s for s in segments if s["part"] == passage["part"]]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous source segment")

    normalized = " ".join(matches[0]["text"].split())
    quote = passage["text"]
    span = passage.get("normalized_segment_span")

    if span is None:
        start = normalized.find(quote)
        if start < 0 or normalized.find(quote, start+1) >= 0:
            raise ValueError("Quotation is absent or ambiguous")
        span = [start, start+len(quote)]

    if normalized[span[0]:span[1]] != quote:
        raise ValueError("Quotation does not match its recorded source span")

    return {
        "source_family": sha,
        "sources": document["sources"],
        "title": document["title"],
        "turns_file": str(path),
        "turn": passage["turn"],
        "part": passage["part"],
        "recorded_role": passage["role"],
        "normalized_segment_span": span,
        "offset_basis": "whitespace_normalized_extracted_segment",
        "quotation": quote,
        "quotation_sha256": hashlib.sha256(quote.encode()).hexdigest(),
    }

rationales = {
    "unsupported_association":
        "The retrieved excerpt does not substantively address this probe.",
    "textual_reuse":
        "Both excerpts reproduce substantially the same poem.",
    "shared_named_reference":
        "Both excerpts explicitly refer to Jacques Ellul.",
}
proposals = []

for case in load(FIXTURE)["cases"]:
    proposals.append({
        "probe": case["probe"],
        "target": case["target"],
        "relation": case["reviewed_relation"],
        "rationale": rationales[case["reviewed_relation"]],
        "retrieval_run": str(PARENT),
        "retrieval_method": "raw",
    })

current = {
    r["probe_id"]: r
    for r in load(CURRENT / "passage-neighbour-review.json")["results"]
}
emotion = current["emotion_and_philosophy"]

for method, title, turn in [
    ("raw", "The Podman Prophecies", 29),
    ("centred", "Circular Reasoning Explained", 74),
]:
    hit = next(
        h for h in emotion["methods"][method]
        if h["title"] == title and h["turn"] == turn
    )
    proposals.append({
        "probe": emotion["probe"],
        "target": hit,
        "relation": "unsupported_association",
        "rationale": (
            "The displayed passage supplies no specific support for the "
            "Ellul/dialogue connection sought by this probe."
        ),
        "retrieval_run": str(CURRENT),
        "retrieval_method": method,
    })

mortal = current["mortal_computation"]
hit = next(
    h for h in mortal["methods"]["raw"]
    if h["title"] == "Dealing with uncertainty"
)
proposals.append({
    "probe": mortal["probe"],
    "target": hit,
    "relation": "topical_similarity",
    "rationale": (
        "Both excerpts discuss cognition and artificial intelligence in "
        "relation to biological or engineered systems. This is a broad "
        "topical connection, without a claim of influence."
    ),
    "retrieval_run": str(CURRENT),
    "retrieval_method": "raw",
})

# Validate every proposed anchor before opening the ledger for appending.
events = []
for proposal in proposals:
    event = {
        "event_type": "relationship_review",
        "scope": "specific_passage_pair",
        "reviewer": "assistant",
        "review_status": "provisional",
        "relation": proposal["relation"],
        "rationale": proposal["rationale"],
        "source": anchor(proposal["probe"]),
        "target": anchor(proposal["target"]),
        "retrieval_run": proposal["retrieval_run"],
        "retrieval_method": proposal["retrieval_method"],
    }
    canonical = json.dumps(
        event, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")
    event["event_id"] = hashlib.sha256(canonical).hexdigest()
    events.append(event)

LEDGER.parent.mkdir(parents=True, exist_ok=True)
existing = rows(LEDGER) if LEDGER.exists() else []
if LEDGER.exists() and LEDGER.stat().st_size:
    if not LEDGER.read_bytes().endswith(b"\n"):
        raise SystemExit("Ledger lacks a final newline; inspect before appending.")

known = {e["event_id"] for e in existing}
added = []
with LEDGER.open("a", encoding="utf-8") as stream:
    for event in events:
        if event["event_id"] in known:
            continue
        event["recorded_at"] = datetime.now(timezone.utc).isoformat()
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        stream.flush()
        known.add(event["event_id"])
        added.append(event)
        print(
            event["relation"], "|",
            event["source"]["title"], "->", event["target"]["title"]
        )

all_events = existing + added
print("\nAdded:", len(added))
print("Total reviews:", len(all_events))
print("Relations:", dict(Counter(e["relation"] for e in all_events)))
print("Saved:", LEDGER)
