"""One source of truth for the headings a sources section may use.

Both the quality gate (app/ai/quality/answer_quality.py) and the source parser
(app/tools/web_research/grounding.py) read from here, so a footer that passes the
quality check is always one that can be parsed into source cards.
"""

SOURCE_HEADINGS = (
    "sources",
    "source",
    "ಮೂಲಗಳು",
    "ಮೂಲ",
    "स्रोत",
    "மூலங்கள்",
    "మూలాలు",
    "മൂലം",
    "উৎস",
    "સ્રોત",
    "ਸਰੋਤ",
)
