import re
ADMIN_WORDS = set('\na an the of all another complete full updated brief short little\nsummary summarize summarise recap overview list topics theses original ideas\nwhole entire conversation discussion discussed beginning start back explanation\nplease give provide write generate could can would you me our this my we\nhave has ve i it with without from no to and thank thanks ok okay sure yes\ncontinue go on now again so far get about\n'.split()) | {'final'}
COMMANDS = {'summary', 'summarize', 'summarise', 'recap', 'overview', 'list', 'continue'}
DOCUMENT_WORDS = set('\na an the this that it please give provide output me\ncitation citations processed processing text from of in\npaper papers document documents article articles source sources\n'.split())

def exclusion_reason(passage):
    text = ' '.join(passage['text'].split())
    words = set(re.findall('\\w+', text.casefold()))
    if passage['role'] == 'prompt' and len(text) <= 240:
        if words and words <= ADMIN_WORDS and words & COMMANDS:
            return 'administrative_request_without_topic_content'
    if passage['role'] == 'prompt' and re.fullmatch('(?:thank you[.!]?\\s*)?(?:any\\s+)?final\\s+(?:words|thoughts)[.!?]?', text, flags=re.I):
        return 'closing_request_without_topic_content'
    if len(text) <= 120 and words and (words <= DOCUMENT_WORDS):
        return 'short_document_processing_fragment'
    span = passage.get('normalized_segment_span')
    if span and span[0] > 0 and (len(text) < 80):
        return 'undersized_trailing_window'
    return None
