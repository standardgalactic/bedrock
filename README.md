# Bedrock

Bedrock provides local tools and reproducible experiments for recovering
archived model interactions, separating prompts from responses, indexing
saved documents chronologically, and testing lightweight retrieval methods.

The project began with an archive of MHTML files and text transcripts in
[Academizer](https://github.com/standardgalactic/academizer). Its purpose is
to make that material searchable while preserving the evidence needed to
interpret it: original filenames, snapshot dates, source identities,
extraction rules, uncertain boundaries, and relationships between exports.

Author: Flyxion

## Browse the archive

The [chronological title catalogue](docs/results/chronological-titles.md)
provides a browsable inventory of archived source paths. A
[tab-separated version](docs/results/chronological-titles.tsv) supports
filtering and further analysis. The
[catalogue summary](docs/results/title-catalog-summary.json) records the
source revision and input metadata used to produce it.

Dates describe saved snapshots. They do not establish when an interaction
began or when an idea was first conceived. Many older snapshots lack a
timezone, so the catalogue sorts by recorded local date and time rather
than claiming a unified UTC chronology. Repeated exports remain visible.

Distinctive original titles are retained even when a document covers
several subjects. Title recovery addresses temporary filenames and generic
interface headings. Accepted display titles are recorded separately from
original filenames in [the title override ledger](reviews/title-overrides.jsonl).

## Recovery results

At source revision `f88585d036bc3ca5d7ed46a280d98777fc536cc2`,
the MHTML-labelled archive contains 1,099 source paths representing
1,095 distinct Git blobs. Inspection identified 1,080 MIME archives,
18 non-MIME files, and one empty file. A `.mhtml` extension therefore
does not by itself establish the file format.

The assembled conversation registry covers 1,087 source paths representing
1,083 distinct blobs. It contains 62,774 extracted turns: 31,329 prompts,
31,421 responses, and 24 records whose role remains unresolved.
These counts describe the extraction checkpoint, before collapsing
different exports of the same provider conversation.

Provider-specific extraction handles several generations of ChatGPT
exports, along with Grok, Claude, Google interfaces, Poe, Copilot,
DeepSeek, ChatPDF, Perplexity, and AI Studio. Other material remains in
separate document categories, including course pages, terminal sessions,
notebooks, navigation pages, and mixed transcripts.

The initial full-text index contains 62,778 searchable records. Its count
exceeds the turn count because separately preserved body segments and two
recovered documents are indexed as additional records.

## What the experiments showed

An initial retrieval smoke test used 48 excerpts from two documents.
All six tested embedding models retrieved the designated source document
within the first three results for four queries. This establishes that the
local pipeline works on that small sample; it is not a general retrieval
benchmark.

A subsequent six-query distinction test compared
`granite-embedding:30m`, `nomic-embed-text`, and a word-overlap baseline.
With prompts and responses searched together, their designated target
passages ranked first in six, five, and four cases respectively.
Restricting candidates to recorded prompts placed the targets first in
all six cases for every method. This demonstrates the value of role
metadata on those selected cases, rather than proving general model
superiority.

A synthetic encoding-damage experiment altered 13 excerpts using an
observed corruption pattern. Both tested embedding models retrieved all
13 clean counterparts first. Encoding repair improved readability, but
this experiment did not demonstrate a retrieval benefit.

A 64-document semantic pilot exposed substantial sensitivity to passage
selection and generic language. Filtering removed administrative requests,
short trailing fragments, and topic-free closing requests, leaving 909
sampled passages in the fourth revision. Mean-centering reduced repeated
neighbour hubs in the pilot, but did not establish that the resulting
associations were substantively correct.

Seven reviewed passage relationships distinguish textual reuse, shared
named references, topical similarity, and unsupported associations.
Filtering preserved the three reviewed supported connections while
removing some unsupported candidates. These are development cases selected
during inspection, not an independent held-out evaluation. Decisions are
preserved in the [relationship ledger](reviews/relationship-ledger.jsonl).

Adding surrounding interaction context to retrieval queries produced
mixed results and sometimes promoted generic summaries or closing remarks.
The experiment does not currently support automatically expanding every
query with adjacent turns.

## Export identity and duplicate handling

File hashes identify byte-level objects, while provider conversation
identifiers can link different exports of the same interaction.
Titles alone are insufficient for either purpose.

A comparison found identical 114-turn sequences under the filenames
“Xonsh_ Python Shell Interface” and “Psychohistorical Themes”.
Another found that the 12 turns in “English in Arabic Text” form an exact
prefix of the 42-turn “Critical Resistance” export. English and Spanish
Clickbait exports share a provider identifier and turn count, but remain
a candidate translation relationship pending full review.

The temporary export `sedFG5W2n` contains all 22 structured turns from
“Gardener of Galaxies” in order when comparison allows the observed
UTF-8-as-Latin-1 encoding damage. Remaining text consists of interface
headings, speaker labels, and a footer. Grouped search therefore prefers
the structured representation while retaining access to the alternate.

These decisions are recorded in the
[export relationship ledger](reviews/export-relationships.jsonl) and
[export preference ledger](reviews/export-preferences.jsonl).
Original source files remain unchanged.

## Local use

The tools are experimental scripts rather than a packaged application.
Run them from the repository root. Existing scripts may refer to specific
timestamped extraction outputs, so a fresh checkout is not yet a complete
one-command reproduction of the development workspace.

The text recovery and full-text search tools use Python and SQLite with
FTS5 support. Model experiments additionally require a local Ollama server
and the models named by their scripts. Acquisition uses GitHub access.

Build the full-text index after producing the archive catalogue and
conversation registry:

```bash
python3 bedrock_search.py build
```

Search the index directly:

```bash
python3 bedrock_search.py search 'morphogenetic' --role prompt --limit 10
```

Use reviewed export relationships to group repeated passages:

```bash
python3 search-grouped.py 'xonsh' --limit 10
```

Expose all indexed representations, including reviewed alternate exports:

```bash
python3 search-grouped.py 'xonsh' --limit 10 --all-exports
```

Regenerate the chronological title catalogue:

```bash
python3 export-title-catalog.py
```

Raw downloads, generated extraction runs, model caches, and search indexes
are excluded from Git. Selected small catalogues, fixtures, review
ledgers, and documentation are tracked.

## Interpretation and limitations

A recorded prompt may contain a quotation, article, source code, or output
copied from another model. Prompt role does not establish authorship.
Likewise, semantic proximity does not establish influence, agreement, or
independent development of an idea.

Encoding repairs remain distinguishable from originals. Recovering Unicode
characters does not reconstruct damaged PDF diagrams, mathematical layout,
or missing attachments. Empty message containers and uncertain message
boundaries remain explicit rather than receiving invented content.

The current results support corpus recovery and exploratory retrieval.
Sentiment analysis, geometric placement, and tracing connections to later
projects remain research directions rather than validated findings.

## Reviewed topic browsing

The first reviewed topic page is
[Constructed languages](docs/topics/constructed-languages.md).
It preserves original document titles while grouping relevant passages
under a broader subject category.

[Lightweight categorization experiments](docs/experiments/lightweight-categorization.md)
document activity-classification failures, topic-retrieval comparisons,
and the limits of automatic category assignment.

The [six-model prompt-neighbour pilot](docs/experiments/six-model-neighbours.md)
compares local embedding configurations on 500 prompt segments, including
runtime, neighbour concentration, and an eight-query relevance review.
