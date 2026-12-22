# Six-model prompt-neighbour pilot

This experiment compares six locally installed embedding configurations on
the same 500 unique prompt segments. It examines runtime, neighbour
concentration, and provisionally reviewed relevance.

## Method

Prompt segments were deduplicated using case-preserving,
whitespace-normalized text. Every recorded occurrence was retained.
Candidates sharing any recorded conversation group with the query were
excluded, with source-blob identity used where grouping was unavailable.

Complete normalized text was divided into non-overlapping UTF-8 chunks.
The 384-byte input budget included each model's configured prefix.
Consequently, prefixes slightly change the available text per chunk.

Chunk vectors were individually normalized, averaged with character-count
weights, and normalized again. Neighbours were ranked by raw cosine
similarity. Ollama truncation was disabled.

These are comparisons of configured pipelines, not isolated architecture
comparisons. Prefixes, model versions, and processing settings are recorded
in each run manifest. Prefix optimality was not established.

## Runtime and neighbour concentration

| Model | Seconds | Dimensions | Maximum first-place frequency | Maximum top-ten frequency |
| --- | ---: | ---: | ---: | ---: |
| Granite embedding 30M | 138.49 | 384 | 55 | 389 |
| MiniLM 22M | 107.66 | 384 | 10 | 72 |
| Nomic Embed Text | 121.19 | 768 | 17 | 201 |
| Granite embedding 278M | 346.73 | 768 | 44 | 312 |
| EmbeddingGemma 300M | 297.22 | 768 | 16 | 123 |
| Nomic Embed Text v2 MoE | 345.72 | 768 | 25 | 183 |

Frequencies count appearances among 500 query results.
Timings include embedding, model loading or cache reads where applicable,
and neighbour calculation. They are single-run observations rather than
controlled repeated latency measurements.

Lower concentration does not by itself establish greater relevance.

## Relevance review

Eight queries were selected using a fixed hash rule, excluding five
previously inspected disagreement queries. Complete query and candidate
passages were reviewed with candidate model identities hidden until ratings
were recorded. Previously seen passages could still be recognized.
Ratings were carried forward for identical query–candidate pairs.

A rating of 0 means no supported substantive connection; 1 means broad
subject overlap; 2 means a specific useful connection. Uncertain cases
were retained rather than forced into a numerical category.

| Model | Specific: 2 | Broad: 1 | Unsupported: 0 | Uncertain |
| --- | ---: | ---: | ---: | ---: |
| Granite embedding 30M | 2 | 4 | 1 | 1 |
| MiniLM 22M | 2 | 3 | 2 | 1 |
| Nomic Embed Text | 2 | 3 | 2 | 1 |
| Granite embedding 278M | 2 | 2 | 3 | 1 |
| EmbeddingGemma 300M | 2 | 2 | 3 | 1 |
| Nomic Embed Text v2 MoE | 2 | 2 | 3 | 1 |

All six configurations retrieved the same specifically relevant passages
for two queries, concerning biological self-organization and cognitive
modularity. They also shared failures involving generic plot requests.

Several larger-model matches resembled the requested activity without
supplying the requested subject matter. For example, a generic request
for connections between earlier topics does not establish a connection
between genome studies, vector spaces, and NLP.

## Interpretation

The larger models produced no additional specifically useful matches
within this review. MiniLM was the fastest configuration, while Granite
30M had the strongest relevance-rating distribution on these eight queries.

MiniLM is retained as an inexpensive baseline and Granite 30M as a
comparison. These findings do not establish a general model ranking.
The review is small, assistant-rated, and drawn from an existing development
collection. Retrieval relevance is separate from factual accuracy.

## Next experiment

Retain the raw-cosine runs as baselines. Test a retrieval policy that
distinguishes substantive subject evidence from generic task wording.

Administrative or context-dependent passages should remain accessible
rather than being deleted. Filtering, contextual expansion, and alternate
pooling methods should be evaluated as separate configurations.
New relevance examples should be fixed before inspecting their predictions.

## Reproducibility

| Configuration | Run identifier |
| --- | --- |
| Granite 30M, complete text | `8f5a6a712df011c13603015d` |
| MiniLM 22M, complete text | `90bb0667af068937dfcc0509` |
| Nomic Embed Text, complete text | `f99a045a19626e34c1c159d4` |
| Three larger models, complete text | `458afbdda3b4086a47f0d126` |

Public manifests and neighbour outputs are stored under
`docs/results/neighbours/`. Vectors remain in ignored local caches.

The review records are
[the selection plan](../../reviews/neighbour-review-plan-v2.json),
[the initial full-text ratings](../../reviews/neighbour-relevance-v2.json),
[the three-model ratings](../../reviews/neighbour-relevance-three-model-v1.json),
and [the larger-model ratings](../../reviews/neighbour-relevance-larger-models-v1.json).
