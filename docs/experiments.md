# Initial experiments

## Corpus preparation

The initial survey sampled 12 MHTML-labelled files across file-size
ranges. It found genuine MIME archives, plain-text conversations,
explicit HTML speaker roles, and older layouts requiring separate parsers.

Extraction recovered 160 nonempty turns from two conversations:
80 prompts and 80 responses. Encoding repairs remain candidate
transformations with separate audit records. Mathematical layout
damage remains unresolved.

Snapshot dates are recorded separately from unknown conversation dates.
Generic interface titles, including "DeepSeek - Into the Unknown",
must not replace descriptive filenames.

## Retrieval checks

Six embedding models successfully processed 48 excerpts and four queries.
All returned passages from the expected document for each broad query.

On six designated-statement queries, Granite 30M ranked all targets first.
Original Nomic ranked five first. Filtering candidates to recorded prompts
placed all targets first for both models and a word-overlap baseline.

These are small development tests with selected anchors, not general
accuracy estimates. Prompt attribution does not establish authorship
of quoted or pasted material.

## Encoding-damage sensitivity

Controlled corruption altered 13 of the 48 excerpts.
Granite 30M and original Nomic both matched all 13 damaged excerpts
to their clean counterparts in first place.

No ranking changes appeared in the reported designated-query results.
The pasted Nomic summary omitted movement_vs_hearing, so its result
has not been confirmed in this record.

This test demonstrated no retrieval benefit from encoding cleanup.
Its small candidate pool and mostly unchanged target excerpts limit
the conclusion. Readability improved independently of retrieval ranking.

## Next stage

Expand source coverage and extraction reliability. Preserve original
bytes, identify formats before parsing, and record uncertain speaker
boundaries rather than inferring them from alternation alone.
