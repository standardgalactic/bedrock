# Constructed languages

Category identifier: `constructed_languages`

This category covers the design, rationale, grammar, vocabulary,
translation, and use of deliberately constructed human languages.
Individual language names identify subjects within the category rather
than defining the category itself.

The entries below are provisionally reviewed passage examples, not
whole-document classifications. Source paths refer to the pinned
Academizer archive identified in the main README. Snapshot dates describe
saved exports rather than original composition dates.

## Reviewed examples

| Source | Snapshot | Passage | Evidence of relevance |
| --- | --- | --- | --- |
| `stack/Introduction to Lojban.mhtml` | 2023-06-04T12:21:15, timezone unspecified | Prompt, turn 15 | Asks about the rationale behind Lojban, Loglan, Interlingua, and related languages. |
| `stack/Zero-Yield Xerography.mhtml` | 2023-07-28T00:29:02, timezone unspecified | Prompt, turn 17 | Explicitly introduces Ankyran Nuspeak as a constructed language being developed. |
| `stack/Lambiscopolix Whispers.mhtml` | 2023-11-21T16:19:47-04:00 | Prompt, turn 1 | Requests “A poem in Ankyran Nuspeak”. |
| `stack/Functionally Redundant Meanings.mhtml` | Not recorded on this page | Response, turn 4 | Discusses translating Nuspeak and the need for its syntax, grammar, and vocabulary. |

The final entry concerns a model response about language structure.
Its inclusion establishes subject relevance, not the correctness of its
assessment of Nuspeak.

## Category boundaries

Natural-language linguistics, programming languages, language models,
and poetry are neighbouring subjects. Their presence alone does not
establish relevance to constructed languages.

A useful negative example occurs in
`stack/Model tests reasoning effectiveness.mhtml`, prompt turn 113:
“we did not discuss Esperanto”. The passage mentions a constructed
language while explicitly denying that it was the discussion topic.

## Retrieval findings

In a 120-passage sample, the category-description query returned general
linguistics, programming, and machine-intelligence passages without clear
constructed-language evidence in its displayed top five.

Using reviewed examples as embedding queries retrieved
`Functionally Redundant Meanings`, response turn 4, first. Both Nuspeak
examples independently retrieved that passage first. The example asking
about Lojban, Loglan, and Interlingua did not retrieve it within its top five.

Other seed-based results included unsupported poetry and general-language
matches. The relevant result explicitly names Nuspeak, so this experiment
does not establish discovery beyond keyword matching.

The current approach therefore uses explicit searches and reviewed
examples to establish category membership. Embedding neighbours remain
candidates for inspection.

The initial positive and negative examples are preserved in
[the category fixture](../../tests/fixtures/constructed-languages-v1.json).
