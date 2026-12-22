import hashlib
import json
from pathlib import Path

runs = sorted(Path("reports").glob("activity-v2-granite-*/protocol.json"))
protocol_path = runs[-1]
protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
sample_path = Path(protocol["sample"])
sample = json.loads(sample_path.read_text(encoding="utf-8"))
records = {r["sample_id"]: r for r in sample["records"]}

# Deliberately selected clear development examples, not held-out labels.
labels = {
    "C002": ("information_request", "ordinary_prose"),
    "C004": ("information_request", "ordinary_prose"),
    "C006": ("information_request", "ordinary_prose"),
    "C008": ("revision_request", "ordinary_prose"),
    "C011": ("exposition", "ordinary_prose"),
    "C018": ("exposition", "code_or_formal_notation"),
    "C019": ("interaction_management", "ordinary_prose"),
    "C020": ("information_request", "ordinary_prose"),
    "C021": ("interaction_management", "ordinary_prose"),
    "C022": ("interaction_management", "ordinary_prose"),
    "C024": ("statement", "ordinary_prose"),
    "C027": ("exposition", "ordinary_prose"),
    "C028": ("exposition", "ordinary_prose"),
    "C030": ("exposition", "ordinary_prose"),
}

fixture = {
    "status": "assistant_reviewed_provisional",
    "scope": "selected_clear_development_cases",
    "sample": str(sample_path),
    "cases": [],
}

for sample_id, (activity, text_form) in labels.items():
    record = records[sample_id]
    text = record["text"]
    spans = (
        [{"start": 0, "end": len(text)}]
        if len(text) <= 2200 else
        [{"start": 0, "end": 1600},
         {"start": len(text) - 600, "end": len(text)}]
    )
    visible = "\n[INTERVENING TEXT OMITTED]\n".join(
        text[p["start"]:p["end"]] for p in spans
    )
    fixture["cases"].append({
        "sample_id": sample_id,
        "source_family": record["source_family"],
        "sources": record["sources"],
        "turn": record["turn"],
        "part": record["part"],
        "visible_text": visible,
        "visible_text_sha256": hashlib.sha256(
            visible.encode("utf-8")
        ).hexdigest(),
        "expected": {"activity": activity, "text_form": text_form},
    })

target = Path("tests/fixtures/activity-v2-reviewed.json")
target.parent.mkdir(parents=True, exist_ok=True)
payload = json.dumps(fixture, ensure_ascii=False, indent=2) + "\n"
if target.exists() and target.read_text(encoding="utf-8") != payload:
    raise SystemExit("Existing fixture differs; refusing to overwrite.")
target.write_text(payload, encoding="utf-8")

results_path = protocol_path.parent / "results.jsonl"
with results_path.open(encoding="utf-8") as stream:
    predictions = {
        r["sample_id"]: r
        for line in stream if line.strip()
        for r in [json.loads(line)]
    }

activity_correct = form_correct = 0
for case in fixture["cases"]:
    prediction = predictions.get(case["sample_id"], {}).get("prediction", {})
    expected = case["expected"]
    activity_correct += prediction.get("activity") == expected["activity"]
    form_correct += prediction.get("text_form") == expected["text_form"]
    if prediction != expected:
        print(case["sample_id"])
        print("  Expected:", expected)
        print("  Predicted:", prediction)

total = len(fixture["cases"])
print(f"\nActivity agreement: {activity_correct}/{total}")
print(f"Text-form agreement: {form_correct}/{total}")
print("Selected development cases; not overall accuracy.")
print("Saved:", target)
