# Lightweight categorization experiments

These experiments test inexpensive local methods for browsing the
recovered archive. They distinguish activity classification from subject
retrieval. Recorded prompt or response role does not establish authorship,
and a retrieved passage does not automatically belong to a category.

## Activity classification

An initial stratified sample contained 36 passages, balanced across
recorded prompts and responses and short, medium, and long text.

Qwen 0.6B assigned 33 of 36 passages to `exposition_or_summary`.
Twenty supporting quotations failed exact-match validation.
Granite 3B distinguished more activities on the same task, with seven
quotation-validation failures. These counts concern quotation validity,
not classification accuracy.

A revised task separated activity from text form and removed quotation
generation. On 14 selected, provisionally reviewed development examples,
Granite agreed with 10 activity labels and 13 text-form labels.

An activity-only evaluation then used 12 passages from previously unused
source blobs. Reference labels were recorded before predictions, with
multiple acceptable labels for some ambiguous cases. Granite agreed on
6 of 12 cases, with no API or parsing failures.

These are small development evaluations with assistant-reviewed reference
labels. They do not support automatic activity labelling across the
archive. Different source blobs also do not guarantee independent content.

## Subject retrieval

A 36-passage pilot compared Granite 30M embeddings with an unweighted
word-overlap baseline. Broad descriptions missed some explicit examples
of robot control, constructed languages, and formal axioms.

Four narrower descriptions subsequently retrieved their designated
passages first using unchanged passage vectors. Because those descriptions
were written after inspecting the target passages, this is a diagnostic
result rather than held-out retrieval accuracy.

The descriptions were then frozen and applied to 120 fresh passages.
The resulting nearest neighbours still required relevance review.
A subsequent constructed-language experiment found one clearly relevant
top-five passage using reviewed example queries that the category
description had missed, alongside unsupported literary matches.

The [constructed-languages category page](../topics/constructed-languages.md)
records the reviewed examples, exclusions, and interpretation.

## Practical outcome

The current workflow combines lexical search, embedding-based candidate
retrieval, and explicit passage review. It preserves unsuccessful
classifications and unsupported associations as development evidence.

Cosine similarity is not a probability of category membership.
Short title-like phrases, shared names, literary form, and broad conceptual
vocabulary can influence rankings without establishing substantive
relevance. Sampled excerpts can also omit relevant material.

Raw model responses and vectors remain in ignored local reports.
Small reference fixtures, scripts, and selected findings are tracked.
