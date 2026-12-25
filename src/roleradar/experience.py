"""How many years of experience a job asks for, in the job's own numbers."""

import re

from pydantic import BaseModel

_WORDS = {
    word: str(number)
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), start=1
    )
}
_WORD = re.compile(rf"\b({'|'.join(_WORDS)})(?=(?:\s*\(\d+\+?\))?\s*(?:\+|plus|or more|to|-|–)?\s*(?:\w+\s+)?years?\b)", re.I)
_YEARS = re.compile(
    r"(?<![\d.$₹€£])(\d{1,2})(?:\.\d)?\s*(?:\(\d{1,2}\+?\)\s*)?(\+|plus\b|or more\b)?"
    r"(?:\s*(?:-|–|—|to)\s*(\d{1,2})\s*(\+)?)?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_AT_LEAST = re.compile(r"(?:at least|minimum(?: of)?|min\.?|over|more than)\s*$", re.IGNORECASE)
# Years that describe something other than your experience, such as the company's age.
_NOT_BEFORE = re.compile(
    r"(?:last|past|next|first|every|within|after|less than|(?:for|in) (?:over|more than|nearly|almost|under)|age of|aged?)\s*$", re.IGNORECASE
)
_NOT_AFTER = re.compile(
    r"^\W*(?:ago\b|old\b|in business\b(?! \w)|in a row|(?:cliff|vest|contract|warranty|fixed|term|anniversar|degree|bond|commitment|roadmap)\w*"
    r"|of (?:(?:age|history|innovation|growth|success|service|operation)\W*$|college|university|(?:\w+ )?(?:study|education)))",
    re.IGNORECASE,
)
_ABOUT_THE_COMPANY = re.compile(r"\b(?:founded|we've|we have|has been|have been|our (?:founders?|team has|history))\b", re.IGNORECASE)
_PREFERRED = re.compile(r"\b(?:preferred|nice to have|bonus|a plus|ideally|desirable)\b", re.IGNORECASE)
_MOST = 20  # More than this is almost always about the company.

# What a title means when the posting gives no number.
_TITLE_YEARS = [
    (7.0, re.compile(r"\b(?:staff|principal|architect|director|head|vp|vice president|distinguished|fellow)\b", re.IGNORECASE)),
    (6.0, re.compile(r"\b(?:lead|manager)\b", re.IGNORECASE)),
    (4.0, re.compile(r"\b(?:senior|sr)\b", re.IGNORECASE)),
]


class Asked(BaseModel):
    text: str  # Such as "5–8 years" or "8+ years".
    minimum: float


def years_asked(text: str, minimum: float | None = None) -> Asked | None:
    """The most experience the job asks for as a minimum, because every requirement has to be met.

    With `minimum`, the wording that goes with that number.
    """
    must, preferred = [], []
    for line in text.splitlines():
        if not re.search(r"\b(?:years?|yrs?)\b", line, re.IGNORECASE):
            continue
        line = _WORD.sub(lambda match: _WORDS[match[1].lower()], line)
        for found in _YEARS.finditer(line):
            before, after = line[: found.start()], line[found.end() :]
            if _NOT_BEFORE.search(before) or _NOT_AFTER.search(after) or _ABOUT_THE_COMPANY.search(before[-60:]):
                continue
            low, high = int(found[1]), int(found[3]) if found[3] else None
            if low > _MOST or (low == 0 and not high) or (high and high <= low):
                continue
            more = "+" if found[2] or found[4] or (_AT_LEAST.search(before) and not high) else ""
            shown = f"{low}–{high}{more}" if high else f"{low}{more}"
            asked = Asked(text=f"{shown} year{'' if shown == '1' else 's'}", minimum=low)
            (preferred if _PREFERRED.search(line) else must).append(asked)
    if minimum is not None:
        return next((a for a in must + preferred if a.minimum == minimum), Asked(text=f"{minimum:g}+ years", minimum=minimum))
    return max(must or preferred, key=lambda asked: asked.minimum, default=None)


def years_needed(title: str | None, asked: Asked | None) -> float | None:
    if asked:
        return asked.minimum
    return next((years for years, words in _TITLE_YEARS if words.search(title or "")), None)
