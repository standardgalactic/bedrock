"""Compare cross-conversation prompt neighbours using local embedding models.

Run from the repository root. Interrupted embedding batches can be resumed.
Public results contain identifiers and provenance, not prompt text.
"""
import argparse
import hashlib
import json
import re
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np

MODELS = {
    "all-minilm:22m": "",
    "granite-embedding:30m": "",
    "granite-embedding:278m": "",
    "nomic-embed-text:latest": "clustering: ",
    "nomic-embed-text-v2-moe:latest": "search_document: ",
    "embeddinggemma:300m": "title: none | text: ",
}
VERSION = "prompt-neighbours-v2"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def encoded(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_json(path, value):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def api(host, route, payload=None):
    request = urllib.request.Request(
        host.rstrip("/") + route,
        data=None if payload is None else encoded(payload),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        return json.load(response)


def model_digest(host, name):
    models = api(host, "/api/tags")["models"]
    match = next(
        (m for m in models
         if name in {m.get("name"), m.get("model")}
         or name + ":latest" in {m.get("name"), m.get("model")}),
        None,
    )
    if match is None:
        raise ValueError("Model is not installed: " + name)
    return match["digest"]


def conversation_map(path):
    mapping = defaultdict(set)
    if path:
        for group in rows(path):
            for member in group["members"]:
                mapping[member["source_family"]].add(
                    group["conversation_key"]
                )
    ambiguous = [sha for sha, keys in mapping.items() if len(keys) != 1]
    if ambiguous:
        raise ValueError(
            "Multiple conversation keys for a blob; review grouping first: "
            + ", ".join(ambiguous[:5])
        )
    return {sha: next(iter(keys)) for sha, keys in mapping.items()}


def load_prompts(registry, groups):
    unique = {}
    for record in rows(registry):
        path = Path(record["turns_file"])
        raw = path.read_bytes()
        if digest(raw) != record["turns_file_sha256"]:
            raise ValueError("Extraction hash mismatch: " + str(path))

        for turn in rows(path):
            if turn["source_family"] != record["source_family"]:
                raise ValueError("Turn source identity mismatch")
            if turn["role"] != "prompt":
                continue

            # Keep unresolved body parts separate rather than inventing
            # a single merged message.
            segments = turn.get("body_segments") or [{
                "part": 1, "text": turn["text"]
            }]
            for number, segment in enumerate(segments, 1):
                text = " ".join(segment["text"].split())
                if not text:
                    continue
                key = digest(text.encode("utf-8"))
                entry = unique.setdefault(key, {
                    "key": key, "text": text, "occurrences": []
                })
                if entry["text"] != text:
                    raise ValueError("Unexpected text hash collision")
                sha = record["source_family"]
                entry["occurrences"].append({
                    "source_family": sha,
                    "sources": record["sources"],
                    "turn": turn["turn"],
                    "part": segment.get("part", number),
                    "group": groups.get(sha, "blob:" + sha),
                    "review_flags": turn.get("review_flags", []),
                })

    return sorted(unique.values(), key=lambda p: p["key"])


def chunks(text, byte_budget):
    output, current, size = [], [], 0
    for character in text:
        width = len(character.encode("utf-8"))
        if current and size + width > byte_budget:
            output.append("".join(current))
            current, size = [], 0
        current.append(character)
        size += width
    if current:
        output.append("".join(current))
    return output


def normalize(matrix):
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim != 2 or not np.isfinite(matrix).all():
        raise ValueError("Invalid embedding matrix")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if np.any(norms <= 1e-12):
        raise ValueError("Zero embedding encountered")
    return matrix / norms


def embed_batch(args, model, prefix, texts):
    result = api(args.host, "/api/embed", {
        "model": model,
        "input": [prefix + text for text in texts],
        "truncate": False,
    })
    matrix = normalize(result["embeddings"])
    if len(matrix) != len(texts):
        raise ValueError("Embedding count mismatch")
    return matrix


def vectors_for(args, model, prefix, identity, passages, folder):
    folder.mkdir(parents=True, exist_ok=True)
    budget = args.chunk_bytes - len(prefix.encode("utf-8"))
    if budget < 16:
        raise ValueError("Prefix leaves insufficient chunk space")

    matrices = []
    dimension = None
    for start in range(0, len(passages), args.batch):
        batch = passages[start:start + args.batch]
        path = folder / f"{start:07d}.npy"
        if path.exists():
            matrix = np.load(path, allow_pickle=False)
            if matrix.dtype != np.float32:
                raise ValueError("Unexpected cached dtype: " + str(path))
            matrix = normalize(matrix)
        else:
            pooled = []
            for passage in batch:
                text = passage["text"]
                if args.max_chars:
                    text = text[:args.max_chars]
                pieces = chunks(text, budget)
                total = None
                weight_sum = 0
                for offset in range(0, len(pieces), args.batch):
                    part = pieces[offset:offset + args.batch]
                    vectors = embed_batch(args, model, prefix, part)
                    weights = np.array(
                        [len(piece) for piece in part], dtype=np.float32
                    )
                    contribution = (vectors * weights[:, None]).sum(axis=0)
                    if total is None:
                        total = contribution
                    else:
                        total += contribution
                    weight_sum += float(weights.sum())
                pooled.append(total / weight_sum)
            matrix = normalize(np.stack(pooled))
            if model_digest(args.host, model) != identity:
                raise ValueError("Model changed during embedding")
            temporary = path.with_suffix(".tmp")
            with temporary.open("wb") as stream:
                np.save(stream, matrix, allow_pickle=False)
            temporary.replace(path)

        if len(matrix) != len(batch):
            raise ValueError("Cached batch row count mismatch")
        if dimension is None:
            dimension = matrix.shape[1]
        elif matrix.shape[1] != dimension:
            raise ValueError("Cached embedding dimensions differ")
        matrices.append(matrix)
        print(
            f"{model}: {min(start + args.batch, len(passages))}"
            f"/{len(passages)} prompts",
            flush=True,
        )

    if model_digest(args.host, model) != identity:
        raise ValueError("Model digest changed")
    return np.concatenate(matrices)


def neighbours(matrix, passages, k, block_size):
    memberships = defaultdict(set)
    passage_groups = []
    for index, passage in enumerate(passages):
        groups = {o["group"] for o in passage["occurrences"]}
        passage_groups.append(groups)
        for group in groups:
            memberships[group].add(index)

    found = []
    for start in range(0, len(matrix), block_size):
        scores = matrix[start:start + block_size] @ matrix.T
        for offset, row in enumerate(scores):
            index = start + offset
            excluded = set()
            for group in passage_groups[index]:
                excluded.update(memberships[group])
            row[list(excluded)] = -np.inf
            count = min(k, int(np.isfinite(row).sum()))
            if count:
                # Deterministic ordering, including score ties.
                candidates = np.flatnonzero(np.isfinite(row))
                order = np.lexsort((candidates, -row[candidates]))[:count]
                top = candidates[order]
            else:
                top = []
            found.append([
                [int(i), round(float(row[i]), 6)] for i in top
            ])
        print(
            f"Neighbours: {min(start + block_size, len(matrix))}"
            f"/{len(matrix)}",
            flush=True,
        )
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="http://localhost:11434")
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--max-chars", type=int, default=1500,
                        help="opening characters; 0 means complete text")
    parser.add_argument("--chunk-bytes", type=int, default=384,
                        help="maximum UTF-8 bytes including model prefix")
    parser.add_argument("--score-block", type=int, default=256)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--models", nargs="+", default=list(MODELS))
    parser.add_argument("--groups", type=Path)
    parser.add_argument("--cache", type=Path,
                        default=Path("derived/embeddings"))
    parser.add_argument("--out", type=Path,
                        default=Path("docs/results/neighbours"))
    args = parser.parse_args()

    if min(args.batch, args.score_block, args.k) < 1:
        parser.error("batch, score-block, and k must be positive")
    if args.max_chars < 0 or not 64 <= args.chunk_bytes <= 384:
        parser.error("max-chars must be nonnegative; chunk-bytes must be 64–384")
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    if len(set(args.models)) != len(args.models):
        parser.error("models must not contain duplicates")
    unknown = set(args.models) - MODELS.keys()
    if unknown:
        parser.error("No configured input prefix for: " + ", ".join(unknown))

    registries = sorted(
        Path("derived").glob("corpus-registry-*/registry.jsonl")
    )
    if not registries:
        raise SystemExit("No conversation registry found")
    registry = registries[-1]

    if args.groups is None:
        available = sorted(
            Path("reports").glob("conversation-groups-*/groups.jsonl")
        )
        if not available:
            raise SystemExit("No conversation-group report found")
        args.groups = available[-1]

    passages = load_prompts(registry, conversation_map(args.groups))
    passages = passages[:args.limit]
    if not passages:
        raise SystemExit("No nonempty prompt segments found")

    identities = {}
    for model in args.models:
        try:
            identities[model] = {
                "digest": model_digest(args.host, model),
                "prefix": MODELS[model],
            }
        except Exception as error:
            identities[model] = {"discovery_error": str(error)}

    inventory = [{
        "id": index,
        "key": passage["key"],
        "normalized_characters": len(passage["text"]),
        "embedded_characters": (
            min(len(passage["text"]), args.max_chars)
            if args.max_chars else len(passage["text"])
        ),
        "occurrences": passage["occurrences"],
    } for index, passage in enumerate(passages)]

    manifest = {
        "version": VERSION,
        "registry": str(registry),
        "registry_sha256": digest(registry.read_bytes()),
        "groups": str(args.groups),
        "groups_sha256": digest(args.groups.read_bytes()),
        "inventory_sha256": digest(encoded(inventory)),
        "models": identities,
        "max_chars": args.max_chars,
        "chunk_bytes": args.chunk_bytes,
        "batch": args.batch,
        "k": args.k,
        "numpy_version": np.__version__,
        "deduplication": "case_preserving_whitespace_normalized_segment",
        "pooling": "character_weighted_mean_of_unit_chunk_vectors_then_unit",
        "selection": "full_text_sha256_order_then_limit",
        "exclusion": "any_shared_occurrence_conversation_or_fallback_blob",
        "limitation": (
            "Neighbour overlap measures model agreement, not relevance. "
            "Prefixes are configured experimental inputs, not verified "
            "optimal task settings. Unresolved body segments remain separate."
        ),
    }
    run_id = digest(encoded(manifest))[:24]
    output = args.out / run_id
    cache = args.cache / run_id
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)

    for directory in (output, cache):
        existing = directory / "manifest.json"
        if existing.exists():
            if json.loads(existing.read_text(encoding="utf-8")) != manifest:
                raise ValueError("Existing run manifest differs")
        else:
            write_json(existing, manifest)

    # No prompt text in the public inventory or manifest.
    inventory_path = output / "passages.jsonl"
    temporary = output / "passages.jsonl.tmp"
    with temporary.open("w", encoding="utf-8") as stream:
        for passage in inventory:
            stream.write(json.dumps(passage, ensure_ascii=False) + "\n")
    temporary.replace(inventory_path)

    print(f"Run: {run_id}\nPrompt segments: {len(passages)}", flush=True)
    results = {}
    summary = {
        "run_id": run_id, "prompts": len(passages),
        "models": {}, "shared_neighbour_fraction": {},
    }

    for model in args.models:
        began = time.monotonic()
        try:
            identity = identities[model]
            if "discovery_error" in identity:
                raise ValueError(identity["discovery_error"])
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", model)
            name += "-" + digest(model.encode())[:8]
            matrix = vectors_for(
                args, model, MODELS[model], identity["digest"],
                passages, cache / name,
            )
            near = neighbours(
                matrix, passages, args.k, args.score_block
            )
            temporary = output / (name + ".jsonl.tmp")
            with temporary.open("w", encoding="utf-8") as stream:
                for index, neighbours_ in enumerate(near):
                    stream.write(json.dumps({
                        "id": index, "near": neighbours_
                    }) + "\n")
            temporary.replace(output / (name + ".jsonl"))
            results[model] = near
            summary["models"][model] = {
                "dimensions": int(matrix.shape[1]),
                "seconds_including_cache_reads": round(
                    time.monotonic() - began, 2
                ),
                "file": name + ".jsonl",
            }
            del matrix

            names = list(results)
            for position, a in enumerate(names):
                for b in names[position + 1:]:
                    fractions = [
                        len({i for i, _ in x} & {i for i, _ in y}) / len(x)
                        for x, y in zip(results[a], results[b]) if x
                    ]
                    summary["shared_neighbour_fraction"][f"{a} | {b}"] = (
                        round(float(np.mean(fractions)), 6)
                        if fractions else None
                    )
        except Exception as error:
            print(f"{model} failed: {error}", flush=True)
            summary["models"][model] = {"error": str(error)}
        write_json(output / "summary.json", summary)

    print("Results:", output)
    print("Cache:", cache)


if __name__ == "__main__":
    main()
