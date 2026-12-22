# Prompt-neighbour pilot

The pilot used 500 unique, case-preserving, whitespace-normalized prompt
segments with Granite embedding 30M. All recorded occurrences were retained.
Neighbour selection excluded passages sharing a recorded conversation
group, with source-blob identity as the fallback.

All 5,000 opening-only neighbour links passed structural checks.
These checks establish identifier, exclusion, and score consistency,
not semantic relevance.

## Text coverage

| Measurement | Opening 1,500 characters | Complete text |
| --- | ---: | ---: |
| Recorded runtime, seconds | 137.81 | 138.49 |
| Passage 403 first-place appearances | 11 | 6 |
| Passage 403 top-ten appearances | 109 | 71 |

Prompt identities and provenance matched across runs. The same first
neighbour remained for 256 of 500 prompts. Mean top-ten overlap was 0.611.

Complete-text embedding reduced the prominence of an article-header-heavy
passage, but produced a stronger concentration around a broad transcript.
Passage 330 became the first neighbour for 55 prompts and appeared in
389 top-ten lists.

## Mean-centering diagnostic

Subtracting the sample mean and renormalizing reduced passage 330 to zero
first-place appearances and 17 top-ten appearances. The maximum top-ten
frequency across any passage fell from 389 to 34. Mean overlap between
raw and centred top-ten lists was 0.455.

Inspection of five selected replacements did not establish improved
relevance. Some retained only broad topical or lexical connections.
One query about creativity and surprise plausibly related to the original
transcript, while its centred replacement concerned a different use of
compression.

Raw cosine remains the baseline. Centering is retained as a diagnostic
alternative, not an established improvement. These selected inspections
are not an overall retrieval-accuracy evaluation.

## Reproduction

Opening-only run: `3338be6dec3361f3da6d4334`

Complete-text run: `8f5a6a712df011c13603015d`

Vectors remain in ignored local caches. Public run manifests and neighbour
files contain identifiers and provenance rather than prompt text.
