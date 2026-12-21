import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

wanted = {
    "stack/Critiquing Poem Themes.mhtml",
    "stack/Human Brain Processes Information.mhtml",
    "stack/Identity Maintenance and Management Tool.mhtml",
}
survey = Path("reports/layout-survey-20261221T203421694308Z/layouts.jsonl")
with survey.open(encoding="utf-8") as stream:
    records = [json.loads(line) for line in stream if line.strip()]

opening = re.compile(r"(?m)^[ \t]*\*\*(?:[ \t]+(?=\S)|[ \t]*(?=\n|$))")
closing = re.compile(r"\*\*[ \t]*(?=\n|$)")
footer = re.compile(
    r"(?m)^(?:ChatGPT Dec 15 Version\. Free Research Preview\.[^\n]*"
    r"|#ChatGPT)[ \t]*\s*\Z"
)

run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
out = Path("derived") / f"bold-text-corpus-{run}"
out.mkdir(parents=True, exist_ok=False)
totals = Counter()

with (out / "manifest.jsonl").open("x", encoding="utf-8") as manifest:
    for item in records:
        if item["source"] not in wanted:
            continue
        raw = Path(item["local_source"]).read_bytes()
        sha = item["git_blob_sha"]
        actual = hashlib.sha1(
            f"blob {len(raw)}\0".encode("ascii") + raw
        ).hexdigest()
        if actual != sha:
            raise SystemExit("Source hash mismatch: " + item["source"])

        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        artifacts = []
        limit = len(text)
        match = footer.search(text)
        if match:
            limit = match.start()
            artifacts.append({
                "kind": "recognised_interface_footer",
                "source_span": [match.start(), match.end()],
                "text": match.group(),
            })

        starts = list(opening.finditer(text, 0, limit))
        matched = []
        accounted = set()
        cursor = 0
        for index, start in enumerate(starts):
            if start.start() < cursor:
                continue
            end = closing.search(text, start.end(), limit)
            if end is None:
                raise SystemExit("Unpaired delimiter: " + item["source"])
            if (
                index + 1 < len(starts)
                and starts[index+1].start() < end.start()
            ):
                raise SystemExit(
                    "Another opening precedes the closing delimiter: "
                    + item["source"]
                )
            matched.append((start, end))
            accounted.add(text.find("**", start.start(), start.end()))
            accounted.add(end.start())
            cursor = end.end()

        pairs = [
            (
                start, end,
                matched[index+1][0].start()
                if index+1 < len(matched) else limit
            )
            for index, (start, end) in enumerate(matched)
        ]

        # Do not silently ignore other line-initial bold delimiters.
        for marker in re.finditer(r"(?m)^[ \t]*\*\*", text[:limit]):
            if marker.end()-2 not in accounted:
                raise SystemExit(
                    f"Unaccounted bold delimiter in {item['source']} "
                    f"at character {marker.end()-2}; review required."
                )
        if not pairs:
            raise SystemExit("No prompt pairs: " + item["source"])

        turns = []
        def add(role, start, end, evidence):
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end-1].isspace():
                end -= 1
            if start == end and role == "unknown":
                return
            flags = []
            if role == "unknown":
                flags.append("unlabelled_preamble")
            if not text[start:end]:
                flags.append("empty_segment")
            turns.append({
                "turn": len(turns)+1,
                "role": role,
                "text": text[start:end],
                "source_family": sha,
                "sources": [item["source"]],
                "source_span": [start, end],
                "offset_basis": "unicode_characters_normalized_newlines",
                "role_evidence": evidence,
                "rule": "observed_bold_prompt_convention_v2",
                "status": "candidate_extraction",
                "review_flags": flags,
            })

        add("unknown", 0, pairs[0][0].start(), "unlabelled_preamble")
        for start, end, following in pairs:
            add("prompt", start.end(), end.start(), "bold_delimited_block")
            add(
                "response", end.end(), following,
                "following_bold_delimited_prompt"
            )

        target = out / f"{sha}.turns.jsonl"
        with target.open("x", encoding="utf-8") as stream:
            for turn in turns:
                stream.write(json.dumps(turn, ensure_ascii=False) + "\n")

        counts = Counter(t["role"] for t in turns)
        totals.update(counts)
        totals["documents_extracted"] += 1
        report = {
            "source_family": sha,
            "sources": [item["source"]],
            "status": "extracted",
            "output_file": str(target),
            "turns": len(turns),
            "roles": dict(counts),
            "flags": [],
            "turns_with_flags": sum(bool(t["review_flags"]) for t in turns),
            "excluded_artifacts": artifacts,
        }
        manifest.write(json.dumps(report, ensure_ascii=False) + "\n")
        print(json.dumps(item["source"]), dict(counts))
        print("  Preserved separately:", len(artifacts), "footer(s)")

if totals["documents_extracted"] != len(wanted):
    raise SystemExit("Not all requested documents were processed.")

Path("reports/latest-bold-text-pass.txt").write_text(
    str(out), encoding="utf-8"
)
print("\nTotals:", json.dumps(dict(totals), indent=2))
print(f"Saved: {out}")
