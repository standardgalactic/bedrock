import json
from datetime import datetime, timezone
from pathlib import Path

run_path = sorted(
    Path("reports").glob("constructed-language-seeds-*/results.json")
)[-1]
run = json.loads(run_path.read_text(encoding="utf-8"))
passage_path = Path(run["passage_run"])
passage_run = json.loads(passage_path.read_text(encoding="utf-8"))

# Preserve the same candidate exclusions as the combined-seed experiment.
eligible = {row["sample_id"] for row in run["seed_ranking"]}
passages = [
    passage for passage in passage_run["passages"]
    if passage["sample_id"] in eligible
]

results = []
for seed in run["seed_inputs"]:
    ranking = []
    for passage in passages:
        if len(seed["vector"]) != len(passage["vector"]):
            raise SystemExit("Embedding dimensions differ.")
        ranking.append({
            "sample_id": passage["sample_id"],
            "title": passage["title"],
            "sources": passage["sources"],
            "role": passage["role"],
            "turn": passage["turn"],
            "part": passage["part"],
            "cosine": sum(
                a*b for a, b in zip(seed["vector"], passage["vector"])
            ),
            "embedded_excerpts": passage["embedded_excerpts"],
        })
    ranking.sort(key=lambda row: (-row["cosine"], row["sample_id"]))
    results.append({
        "seed_source": seed["source"],
        "seed_turn": seed["turn"],
        "seed_text": seed["embedded_text"],
        "ranking": ranking,
    })

    print(f"\nSEED: {seed['source']} | turn {seed['turn']}")
    print("Input:", seed["embedded_text"])
    for rank, row in enumerate(ranking[:5], 1):
        print(
            f"\n  {rank}. {row['cosine']:.3f} | "
            f"{row['sample_id']} | {row['title']}"
        )
        print(f"     {row['role']} | turn {row['turn']}")
        print("     Opening of first embedded excerpt:")
        print("     " + " ".join(
            row["embedded_excerpts"][0]["text"].split()
        ))

stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
output = Path("reports") / f"individual-topic-seeds-{stamp}"
output.mkdir(parents=True, exist_ok=False)
target = output / "results.json"
target.write_text(
    json.dumps({
        "parent_run": str(run_path),
        "model": run["model"],
        "model_digest": run["model_digest"],
        "new_model_calls": 0,
        "results": results,
    }, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
print("\nSaved:", target)
