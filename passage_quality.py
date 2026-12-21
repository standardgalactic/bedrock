import re

ADMIN_WORDS = set("""
a an the of all another complete full updated brief short little
summary summarize summarise recap overview list topics theses original ideas
whole entire conversation discussion discussed beginning start back explanation
please give provide write generate could can would you me our this my we
have has ve i it with without from no to and thank thanks ok okay sure yes
continue go on now again so far get about
""".split())

COMMANDS = {
    "summary", "summarize", "summarise", "recap", "overview",
    "list", "continue",
}

DOCUMENT_WORDS = set("""
a an the this that it please give provide output me
citation citations processed processing text from of in
paper papers document documents article articles source sources
""".split())

def exclusion_reason(passage):
    text = " ".join(passage["text"].split())
    words = set(re.findall(r"\w+", text.casefold()))

    if passage["role"] == "prompt" and len(text) <= 240:
        if words and words <= ADMIN_WORDS and words & COMMANDS:
            return "administrative_request_without_topic_content"

    if (
        len(text) <= 120
        and words
        and words <= DOCUMENT_WORDS
    ):
        return "short_document_processing_fragment"

    span = passage.get("normalized_segment_span")
    if span and span[0] > 0 and len(text) < 80:
        return "undersized_trailing_window"

    return None
