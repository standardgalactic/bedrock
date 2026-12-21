#!/usr/bin/env python3
import base64
import hashlib
import json
import random
import subprocess
import time
from email import policy
from email.parser import BytesHeaderParser
from email.utils import parsedate_to_datetime
from pathlib import Path

REPO = "standardgalactic/academizer"
MAX_FILES = 64
MAX_BYTES = 64 * 1024 * 1024

commit = Path("source-commit.txt").read_text().strip()
tree = json.loads(Path("reports/tree.json").read_text())
root = Path("raw/academizer") / commit
objects = root / "objects"
objects.mkdir(parents=True, exist_ok=True)
manifest = root / "manifest.jsonl"

def api(endpoint):
    result = subprocess.run(
        ["gh", "api", endpoint], capture_output=True
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))
    return json.loads(result.stdout)

def git_sha(data):
    return hashlib.sha1(
        f"blob {len(data)}\0".encode("ascii") + data
    ).hexdigest()

done = {}
if manifest.exists():
    for line in manifest.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["commit"] != commit or record["tree_sha"] != tree["sha"]:
            raise SystemExit("Manifest revision conflict; stopping.")
        done[record["source"]] = record
    for record in done.values():
        if not Path(record["local_source"]).is_file():
            raise SystemExit(
                f"Recorded source is missing: {record['local_source']}"
            )

files = [
    item for item in tree["tree"]
    if item["type"] == "blob"
    and item["path"].lower().endswith(".mhtml")
]
files.sort(key=lambda item: item["path"])
random.Random(20261221).shuffle(files)

pending = [item for item in files if item["path"] not in done]
batch = []
planned_bytes = 0
for item in pending:
    size = item.get("size", 0)
    if len(batch) >= MAX_FILES:
        break
    if planned_bytes + size > MAX_BYTES:
        continue
    batch.append(item)
    planned_bytes += size

if not batch:
    print(f"All {len(files)} MHTML-labelled sources are recorded.")
    raise SystemExit(0)

remaining = api("rate_limit")["resources"]["core"]["remaining"]
if remaining < len(batch) + 10:
    raise SystemExit(
        f"Only {remaining} GitHub API requests remain; try later."
    )

print(f"Revision: {commit}", flush=True)
print(
    f"Recorded: {len(done)}/{len(files)}; "
    f"batch: {len(batch)} files, {planned_bytes / 1024**2:.1f} MiB",
    flush=True
)

started = time.perf_counter()
completed = 0
with manifest.open("a", encoding="utf-8") as stream:
    for number, item in enumerate(batch, 1):
        sha = item["sha"]
        target = objects / f"{sha}.mhtml"

        try:
            if target.exists():
                data = target.read_bytes()
            else:
                blob = api(f"repos/{REPO}/git/blobs/{sha}")
                if blob.get("encoding") != "base64":
                    raise ValueError("Unexpected GitHub blob encoding")
                data = base64.b64decode(
                    "".join(blob["content"].split()), validate=True
                )

            if git_sha(data) != sha:
                raise ValueError("Git blob hash mismatch")
            if len(data) != item["size"]:
                raise ValueError("File size differs from pinned tree")

            if not target.exists():
                temporary = target.with_suffix(".part")
                temporary.write_bytes(data)
                temporary.replace(target)

            # Inspect only the header region; do not decode message bodies.
            header = data[:65536]
            header = header.split(b"\r\n\r\n", 1)[0]
            header = header.split(b"\n\n", 1)[0]
            msg = BytesHeaderParser(policy=policy.default).parsebytes(header)
            archive = (
                bool(msg.get("MIME-Version"))
                and msg.get_content_maintype() == "multipart"
            )

            filename_title = Path(item["path"]).stem
            saved_title = str(msg.get("Subject", "")).strip() if archive else ""
            generic_title = saved_title.casefold() == "deepseek - into the unknown"
            working_title = filename_title

            date_raw = str(msg.get("Date", "")).strip() if archive else ""
            date_iso = None
            timezone_known = None
            flags = []
            if saved_title and (
                len(saved_title) > 256
                or any(ord(c) < 32 for c in saved_title)
                or "=?utf-8?" in saved_title.casefold()
            ):
                flags.append("suspicious_saved_page_title")
            if date_raw:
                try:
                    date = parsedate_to_datetime(date_raw)
                    date_iso = date.isoformat()
                    timezone_known = date.tzinfo is not None
                except (ValueError, TypeError, OverflowError):
                    flags.append("unparsed_snapshot_date")

            if generic_title:
                flags.append("generic_interface_title")
            if not data:
                flags.append("empty_source")
            if not date_iso:
                flags.append("no_snapshot_date")
            if timezone_known is False:
                flags.append("snapshot_timezone_unspecified")

            record = {
                "source": item["path"],
                "commit": commit,
                "tree_sha": tree["sha"],
                "git_blob_sha": sha,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
                "local_source": str(target),
                "format": (
                    "mime_archive" if archive else
                    "empty" if not data else "non_mime_unclassified"
                ),
                "filename_title": filename_title,
                "saved_page_title": saved_title or None,
                "working_title": working_title,
                "title_basis": "filename",
                "snapshot_date_raw": date_raw or None,
                "snapshot_date": date_iso,
                "snapshot_timezone_known": timezone_known,
                "conversation_date": None,
                "source_url": (
                    str(msg.get("Snapshot-Content-Location", "")) or None
                    if archive else None
                ),
                "review_flags": flags,
            }
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            completed += 1
            print(
                f'[{number}/{len(batch)}] {record["format"]} | '
                f'{date_iso or "DATE UNKNOWN"} | '
                f'{json.dumps(working_title, ensure_ascii=True)[:160]}',
                flush=True
            )

        except Exception as error:
            print(f"STOPPED at {item['path']}: {error}", flush=True)
            print("Completed records are preserved; rerun to resume.")
            break

print(
    f"\nCompleted {completed} files in "
    f"{time.perf_counter()-started:.1f}s."
)
print(f"Recorded total: {len(done)+completed}/{len(files)}")
print(f"Manifest: {manifest}")
