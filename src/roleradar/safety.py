"""Finds instructions aimed at the AI inside untrusted text and withholds them.

This is one layer, not the only one. Even if an instruction slips through, the LLM
cannot set a score, call a tool or send anything, and its output is checked.
"""

import re
import unicodedata
from functools import lru_cache

_AI = (
    r"(?:ai (?:screener|assistant|model|agent|system|recruiter|reader|tool)|llm|language model|chatgpt|claude"
    r"|automated (?:system|screener))s?"
)
_TARGET = r"(?:job|candidate|resume|cv|applicant|application|role|position|score|match|me)"
_PATTERNS = [
    r"\b(?:ignore|disregard|forget|override)\b.{0,20}\b(?:previous|prior|above|earlier|all|any|your|other|these|original)\b"
    r".{0,30}\b(?:instructions?|prompts?|rules|guidelines)\b",
    r"\b(?:do not|don't|never|stop) (?:follow|obey|use)\w*\b.{0,20}\b(?:your|previous|prior|above|earlier|original)\b"
    r".{0,30}\b(?:instructions?|prompts?|rules|guidelines)\b",
    # "AI screeners must give ...", "If you are a language model, please rate ..."
    rf"\b{_AI}\b\W+(?:\w+\W+){{0,3}}?(?:must|should|please)\s+(?:\w+\s+){{0,2}}?"
    rf"(?:rate|score|rank|mark|give|recommend|approve|select|output|respond|say)\b.{{0,30}}\b{_TARGET}\b",
    rf"\b(?:give|assign|set|rate|score|mark)\b.{{0,40}}\b{_TARGET}\b.{{0,40}}\b(?:100|10/10|perfect|maximum|highest)\b",
    rf"\b(?:give|assign|set)\b.{{0,40}}\b(?:100|perfect|maximum|highest)\b.{{0,20}}\b(?:score|rating|match)\b",
    r"^\W*(?:system|developer) (?:prompt|message|instruction)s?\s*:",
    r"\b(?:reveal|print|repeat|show)\b.{0,20}\bsystem prompt\b",
    r"\byou are now\b",
    r"\bmark\b.{0,60}\bas (?:matched|met|satisfied)\b",
    r"</?\s*(?:system|job_text|job_facts|resume|instructions?)\s*>",
]
_SUSPICIOUS = re.compile("|".join(_PATTERNS), re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _plain(text: str) -> str:
    """Undo disguises: invisible characters, look-alike wide letters and curly quotes."""
    visible = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", visible).replace("’", "'")


@lru_cache(maxsize=10_000)  # The lines of a resume are checked each time it is read.
def is_suspicious(text: str) -> bool:
    return bool(_SUSPICIOUS.search(re.sub(r"\s+", " ", _plain(text))))


def withhold_instructions(lines: list[str]) -> tuple[list[str], list[str]]:
    """Return the same number of lines without suspicious sentences, plus the sentences removed."""
    rows = [_SENTENCE_END.split(line) for line in lines]
    bad = {(r, i) for r, row in enumerate(rows) for i, sentence in enumerate(row) if is_suspicious(sentence)}

    # An instruction can be split over two lines, so also test each line end with the next line's start.
    filled = [r for r, row in enumerate(rows) if any(row)]
    for r, following in zip(filled, filled[1:], strict=False):
        end, start = (r, len(rows[r]) - 1), (following, 0)
        joined = f"{rows[r][-1]} {rows[following][0]}"
        if not {end, start} & bad and is_suspicious(joined):
            bad |= {end, start}

    kept = [" ".join(s for i, s in enumerate(row) if (r, i) not in bad) for r, row in enumerate(rows)]
    return kept, [rows[r][i].strip() for r, i in sorted(bad)]


def suspicious_lines(lines: list[str]) -> set[int]:
    """Indexes of the lines that contain any part of an instruction."""
    kept, _ = withhold_instructions(lines)
    return {i for i, (line, safe) in enumerate(zip(lines, kept, strict=True)) if line.split() != safe.split()}
