import hashlib
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MODEL = "granite4.1:3b"

samples = sorted(
    Path("reports").glob("activity-heldout-sample-*/sample.json")
)
sample_path = samples[-1]
sample_bytes = sample_path.read_bytes()
sample = json.loads(sample_bytes)

protocols = sorted(
    Path("reports").glob("activity-v2-granite-*/protocol.json")
)
previous = json.loads(protocols[-1].read_text(encoding="utf-8"))
marker = "Classify text form separately:"
if marker not in previous["instructions"]:
    raise SystemExit("Expected activity definitions not found.")
instructions = previous["instructions"].split(marker, 1)[0].strip()
instructions += "\n\nReturn only activity using the required schema."

activities = previous["schema"]["properties"]["activity"]["enum"]
schema = {
    "type": "object",
    "properties": {
        "activity": {"type": "string", "enum": activities},
    },
    "required": ["activity"],
    "additionalProperties": False,
}

accepted = {
    "C001": ["interaction_management", "evaluation"],
    "C002": ["uncertain"],
    "C003": ["exposition"],
    "C004": ["information_request", "revision_request"],
    "C005": ["exposition"],
    "C006": ["exposition"],
    "C007": ["interaction_management"],
    "C008": ["interaction_management", "uncertain"],
    "C009": ["evaluation"],
    "C010": ["exposition"],
    "C011": ["exposition"],
    "C012": ["exposition"],
}

cases = []
for record in sample["records"]:
    text = record["text"]
    visible = (
        text if len(text) <= 2200 else
        text[:1600] + "\n[INTERVENING TEXT OMITTED]\n" + text[-600:]
    )
    cases.append({
        "sample_id": record["sample_id"],
        "source_family": record["source_family"],
        "sources": record["sources"],
        "turn": record["turn"],
        "part": record["part"],
        "visible_text": visible,
        "visible_text_sha256": hashlib.sha256(
            visible.encode("utf-8")
        ).hexdigest(),
        "accepted_activities": accepted[record["sample_id"]],
    })

fixture = {
    "status": "assistant_reviewed_provisional_before_predictions",
    "sample": str(sample_path),
    "sample_sha256": hashlib.sha256(sample_bytes).hexdigest(),
    "note": (
        "Fresh-source development evaluation. Some cases have multiple "
        "acceptable labels. Not independently human-adjudicated."
    ),
    "cases": cases,
}
fixture_path = Path("tests/fixtures/activity-heldout-v1.json")
fixture_path.parent.mkdir(parents=True, exist_ok=True)
payload = json.dumps(fixture, ensure_ascii=False, indent=2) + "\n"
if fixture_path.exists() and fixture_path.read_text(encoding="utf-8") != payload:
    raise SystemExit("Existing fixture differs; refusing to overwrite.")
fixture_path.write_text(payload, encoding="utf-8")

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"activity-heldout-granite-{stamp}"
output.mkdir(parents=True, exist_ok=False)
(output / "protocol.json").write_text(
    json.dumps({
        "model": MODEL,
        "fixture": str(fixture_path),
        "instructions": instructions,
        "schema": schema,
        "parent_protocol": str(protocols[-1]),
        "change": "activity_only; explicit passage boundaries",
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)

correct = 0
errors = 0
with (output / "results.jsonl").open("w", encoding="utf-8") as stream:
    for case in cases:
        started = time.monotonic()
        result = {"sample_id": case["sample_id"]}
        try:
            request = urllib.request.Request(
                "http://localhost:11434/api/chat",
                data=json.dumps({
                    "model": MODEL,
                    "stream": False,
                    "think": False,
                    "format": schema,
                    "messages": [
                        {"role": "system", "content": instructions},
                        {
                            "role": "user",
                            "content": (
                                "<archive_passage>\n"
                                + case["visible_text"]
                                + "\n</archive_passage>"
                            ),
                        },
                    ],
                    "options": {
                        "temperature": 0,
                        "num_ctx": 8192,
                        "num_predict": 80,
                    },
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=180) as response:
                answer = json.load(response)
            prediction = json.loads(answer["message"]["content"])
            label = prediction.get("activity")
            agreement = label in case["accepted_activities"]
            correct += agreement
            result.update(
                api_response=answer,
                prediction=prediction,
                accepted_activities=case["accepted_activities"],
                agreement=agreement,
            )
            print(
                f"{case['sample_id']} | {label} | "
                f"accepted={case['accepted_activities']} | "
                f"agreement={agreement}",
                flush=True,
            )
        except Exception as error:
            errors += 1
            result["error"] = str(error)
            print(f"{case['sample_id']} | ERROR: {error}", flush=True)
        result["elapsed_seconds"] = round(time.monotonic() - started, 3)
        stream.write(json.dumps(result, ensure_ascii=False) + "\n")
        stream.flush()

print(f"\nAgreement: {correct}/{len(cases)}; API/parsing errors: {errors}")
print("Saved:", output)
