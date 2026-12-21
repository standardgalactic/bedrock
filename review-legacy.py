import json
from collections import Counter
from pathlib import Path

folder = Path("derived/legacy-corpus-20261221T204138472110Z")

def read_jsonl(path):
    records = []
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise SystemExit(
                    f"Invalid JSON in {path}, physical line {number}: {error}"
                )
    return records

documents = []
flags = Counter()

for report in read_jsonl(folder / "manifest.jsonl"):
    if report["status"] != "extracted":
        print("EXTRACTION ERROR:", report["sources"], report.get("error"))
        continue
    turns = read_jsonl(Path(report["output_file"]))
    unknown = [t for t in turns if t["role"] == "unknown"]
    documents.append((report, turns, unknown))
    flags.update(
        flag for turn in turns for flag in turn["review_flags"]
    )

affected = sorted(
    (d for d in documents if d[2]),
    key=lambda d: len(d[2]), reverse=True
)

print("UNRESOLVED TURNS BY DOCUMENT")
for report, turns, unknown in affected:
    print(
        f"{len(unknown)} unresolved / {len(turns)} turns | "
        + json.dumps(report["sources"])
    )

print("\nUNRESOLVED EXAMPLES")
for report, turns, unknown in affected[:8]:
    print("\nSources:", json.dumps(report["sources"]))
    for turn in unknown[:2]:
        pos = turn["turn"] - 1
        print("Flags:", turn["review_flags"])
        for nearby in turns[max(0, pos-1):pos+2]:
            preview = " ".join(nearby["text"].split())[:160]
            print(
                f'{nearby["turn"]} {nearby["role"]}: '
                + json.dumps(preview)
            )

print("\nASSIGNED-ROLE SPOT CHECK")
clean = sorted(
    (d for d in documents if not d[2]),
    key=lambda d: d[0]["sources"][0]
)
if clean:
    for index in sorted({0, len(clean)//2, len(clean)-1}):
        report, turns, _ = clean[index]
        print("\nSources:", json.dumps(report["sources"]))
        for role in ("prompt", "response"):
            turn = next((t for t in turns if t["role"] == role), None)
            if turn:
                print(role + ": " + json.dumps(
                    " ".join(turn["text"].split())[:200]
                ))

print("\nReview flags:", dict(flags))
print("Documents read successfully:", len(documents))
