import json
import re
from pathlib import Path

def rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]

registry = Path(
    "derived/corpus-registry-20261221T210216307085Z/registry.jsonl"
)
survey = Path(
    "reports/layout-survey-20261221T203421694308Z/layouts.jsonl"
)
covered = {
    source for record in rows(registry) for source in record["sources"]
}

patterns = {
    "Human_AI": r"(?mi)^[ \t]*(?:Human|AI):",
    "User_Assistant": r"(?mi)^[ \t]*(?:User|Assistant):",
    "You_ChatGPT": r"(?mi)^[ \t]*(?:You|ChatGPT):",
    "bold_line_start": r"(?m)^\*\*",
    "markdown_heading": r"(?m)^#{1,6}\s",
    "html_tag": r"(?i)<(?:html|body|div|p|title)(?:\s|>)",
}

for record in sorted(rows(survey), key=lambda r: r["source"]):
    if record["source"] in covered:
        continue
    if record["family"] not in {
        "non_mime_needs_inspection", "inspection_error"
    }:
        continue

    raw = Path(record["local_source"]).read_bytes()
    print("\nSOURCE:", json.dumps(record["source"]))
    print("Bytes:", len(raw))

    try:
        text = raw.decode("utf-8")
        print("Decoding: strict UTF-8")
    except UnicodeDecodeError as error:
        print("UTF-8 error:", str(error))
        # A diagnostic view only, not an accepted encoding decision.
        try:
            text = raw.decode("cp1252")
            print("Diagnostic preview: Windows-1252 candidate")
        except UnicodeDecodeError:
            text = raw.decode("latin1")
            print("Diagnostic preview: Latin-1 byte mapping")

    print("Markers:", {
        name: len(re.findall(pattern, text))
        for name, pattern in patterns.items()
        if re.search(pattern, text)
    })
    print("START:", json.dumps(text[:750]))
    if len(text) > 750:
        print("END:", json.dumps(text[-250:]))
