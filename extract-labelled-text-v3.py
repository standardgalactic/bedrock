import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

survey = Path("reports/layout-survey-20261221T203421694308Z")
groups = defaultdict(list)
for record in rows(survey / "layouts.jsonl"):
    if (
        record["family"] == "labelled_text_candidate"
        or record["source"] == "stack/Test question.mhtml"
    ):
        groups[record["git_blob_sha"]].append(record)

marker = re.compile(r"(?m)^[ \t]*(Human|AI):[ \t]*")
roles = {"Human": "prompt", "AI": "response"}

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"labelled-text-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for sha, aliases in sorted(groups.items()):
        item = aliases[0]
        sources = sorted(a["source"] for a in aliases)
        report = {
            "source_family": sha,
            "sources": sources,
            "flags": [],
        }
        try:
            raw = Path(item["local_source"]).read_bytes()
            actual = hashlib.sha1(
                f"blob {len(raw)}\0".encode("ascii") + raw
            ).hexdigest()
            if actual != sha:
                raise ValueError("Source blob hash mismatch")

            text = raw.decode("utf-8")
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            candidates = list(marker.finditer(text))
            markers = []
            preserved_inline_labels = []
            for match in candidates:
                line_end = text.find("\n", match.end())
                if line_end < 0:
                    line_end = len(text)
                inline = bool(text[match.end():line_end].strip())

                if markers:
                    previous = markers[-1]
                    previous_end = text.find("\n", previous.end())
                    if previous_end < 0:
                        previous_end = len(text)
                    previous_standalone = not text[
                        previous.end():previous_end
                    ].strip()
                    repeated = match.group(1) == previous.group(1)
                    gap_empty = not text[
                        previous.end():match.start()
                    ].strip()

                    if inline and previous_standalone and repeated and gap_empty:
                        preserved_inline_labels.append({
                            "source_span": [match.start(), match.end()],
                            "reason": "inline_repeat_after_standalone_label",
                        })
                        continue
                markers.append(match)
            if not markers:
                raise ValueError("No supported standalone speaker labels")

            turns = []
            def add(role, start, end, label=None):
                while start < end and text[start].isspace():
                    start += 1
                while end > start and text[end-1].isspace():
                    end -= 1
                if start == end and label is None:
                    return
                flags = []
                if role == "unknown":
                    flags.append("unlabelled_preamble")
                if start == end:
                    flags.append("empty_labelled_segment")
                preserved = [
                    item for item in preserved_inline_labels
                    if start <= item["source_span"][0] < end
                ]
                if preserved:
                    flags.append("preserved_inline_label_needs_review")
                turns.append({
                    "turn": len(turns)+1,
                    "preserved_inline_labels": preserved,
                    "role": role,
                    "text": text[start:end],
                    "source_family": sha,
                    "sources": sources,
                    "source_span": [start, end],
                    "offset_basis": "unicode_characters_normalized_newlines",
                    "speaker_label": label,
                    "rule": "line_initial_Human_AI_labels_v3",
                    "status": "candidate_extraction",
                    "review_flags": flags,
                })

            add("unknown", 0, markers[0].start())
            for index, match in enumerate(markers):
                end = (
                    markers[index+1].start()
                    if index+1 < len(markers) else len(text)
                )
                add(
                    roles[match.group(1)], match.end(), end,
                    match.group(1)
                )

            target = out / f"{sha}.turns.jsonl"
            with target.open("x", encoding="utf-8") as stream:
                for turn in turns:
                    stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

            counts = Counter(t["role"] for t in turns)
            totals.update(counts)
            totals["documents_extracted"] += 1
            report.update({
                "status": "extracted",
                "output_file": str(target),
                "turns": len(turns),
                "roles": dict(counts),
                "turns_with_flags": sum(
                    bool(t["review_flags"]) for t in turns
                ),
            })
            print(json.dumps(sources))
            print(" ", dict(counts))
            for turn in turns[:2]:
                print(
                    f'  {turn["role"]}: '
                    + json.dumps(" ".join(turn["text"].split())[:150])
                )

        except Exception as error:
            report.update({"status": "error", "error": str(error)})
            totals["document_errors"] += 1
            print("ERROR:", json.dumps(sources), str(error))

        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")

print("\nTotals:", json.dumps(dict(totals), indent=2))
print(f"Saved: {out}")

Path("reports/latest-labelled-text-pass.txt").write_text(
    str(out), encoding="utf-8"
)
