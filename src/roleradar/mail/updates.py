"""Reads what an email says about a job application, with plain rules.

An email counts only if one sentence clearly states a status and the company is named.
Otherwise it is ignored, because a wrong status is worse than a missing one.
"""

import email
import email.policy
import re
from datetime import date
from email.utils import parseaddr, parsedate_to_datetime

from roleradar.applications import EmailUpdate
from roleradar.sources.boards import html_to_text

# Gmail search for emails that may be about an application. Braces mean "any of these".
QUERY = (
    "{subject:application subject:applying subject:applied subject:interview subject:candidacy subject:candidature"
    ' subject:"offer letter" subject:"your interest in"} -category:promotions newer_than:30d'
)

_STATES = [
    ("rejected", re.compile(
        r"\b(?:not (?:be )?(?:moving|move|proceed\w*|progress\w*|going) (?:forward|ahead|further|with your)"
        r"|(?:won't|will not|unable to|cannot) (?:be )?(?:mov\w+|proceed\w*|progress\w*) (?:forward|ahead|further|with your)"
        r"|(?:move|moving|proceed|proceeding|go|going) (?:forward|ahead)? ?with (?:other|another) (?:candidate|applicant)s?"
        r"|not (?:been )?(?:selected|shortlisted|successful)|no longer (?:under|being) consider\w*"
        r"|regret to inform|(?:position|role) has (?:already )?been filled)\b", re.I)),
    ("offer", re.compile(
        r"\b(?:(?:pleased|delighted|happy|excited|thrilled) to (?:offer you|extend (?:you )?(?:an|the) offer)"
        r"|(?:attached|enclosed) (?:is )?(?:your|the) offer letter|your offer letter)\b", re.I)),
    ("interview", re.compile(
        r"\b(?:invite you (?:to|for) (?:an? |the )?(?:[\w-]+ ){0,4}(?:interview|call|round|assessment)"
        r"|(?:schedule|book) (?:an?|your|the) (?:[\w-]+ ){0,3}(?:interview|call)"
        r"|interview (?:is|has been) (?:scheduled|confirmed)|(?:selected|shortlisted) for (?:an?|the) (?:[\w-]+ ){0,3}"
        r"(?:interview|round))\b", re.I)),
    ("applied", re.compile(
        r"\b(?:thank(?:s| you) for (?:applying|your application|submitting your application)"
        r"|application (?:was|has been|is) (?:successfully )?(?:sent|received|submitted)"
        r"|(?:have|we've) (?:successfully )?received your application|(?:have )?successfully applied)\b", re.I)),
]  # fmt: skip
# "If you are selected, we will invite you to an interview" says nothing about you yet.
_MAYBE = re.compile(r"\b(?:if|should|may|might|whether|once|in case|when)\b", re.I)

_NAME = r"(?P<company>[A-Z0-9][\w&.'’+-]*(?: (?:[A-Z0-9][\w&.'’+-]*|of|and|&)){0,5})"
_ROLE = r"(?:the |our )?(?P<title>[A-Z][^.!?\n]{2,80}?)(?: (?:role|position|opening|job))?"
_SUBJECTS = [
    re.compile(rf"(?i:applying (?:for|to)) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:application (?:to|for)) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:interest in) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:application was sent to|applying (?:to|at|with)|application (?:to|at|with)|interest in) {_NAME}"),
]
_ROLE_ALONE = re.compile(
    r"(?:for|to) (?:the |our )?(?:(?:position|role) of )?(?P<title>[A-Z](?:(?! for | to )[^.!?\n]){2,80}?) (?:role|position|opening)\b"
)
# "Acme Hiring Team" and "Acme Careers" name the company. "no-reply" and "Talent Team" do not.
_SENDER_EXTRAS = re.compile(
    r"\b(?:hiring|recruiting|recruitment|talent|careers?|jobs?|team|acquisition|hr|human resources|notifications?"
    r"|people|via .*|at|from|the|no-?reply|do not reply)\b|[|,()@-]", re.I
)  # fmt: skip
_BOARDS = {"linkedin", "naukri", "indeed", "greenhouse", "lever", "ashby", "workday", "smartrecruiters", "workable"}


def read_update(message: bytes) -> EmailUpdate | None:
    parsed = email.message_from_bytes(message, policy=email.policy.default)
    try:
        body = parsed.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        text = html_to_text(text) if body and body.get_content_subtype() == "html" else text
        subject, sender = str(parsed["Subject"] or ""), parseaddr(str(parsed["From"] or ""))[0]
        received = parsedate_to_datetime(str(parsed["Date"])).date()
    except (LookupError, ValueError, TypeError):  # Unknown character set, or a missing or broken date.
        return None
    # Quoted earlier emails are not news.
    text = re.split(r"\n\s*(?:On .{5,80} wrote:|-+ ?Original Message)", text[:20_000])[0]
    sentences = [subject, *_sentences(text)]
    state, quote = _state(sentences)
    company, title = _names(sentences, sender)
    if not state or not company:
        return None
    return EmailUpdate(state=state, company=company, title=title, quote=quote[:240], received=min(received, date.today()))


def _sentences(text: str) -> list[str]:
    # A single line break is only wrapping. A blank line ends a sentence.
    blocks = re.split(r"\n\s*\n", text.replace("\r", ""))
    return [
        sentence.strip()
        for block in blocks
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(block.replace("’", "'").split()))
        if sentence.strip()
    ]


def _state(sentences: list[str]) -> tuple[str | None, str]:
    for state, pattern in _STATES:
        for sentence in sentences:
            if pattern.search(sentence) and (state == "applied" or not _MAYBE.search(sentence)):
                return state, sentence
    return None, ""


def _names(sentences: list[str], sender: str) -> tuple[str | None, str | None]:
    company = title = None
    for sentence in sentences:
        for pattern in _SUBJECTS:
            if match := pattern.search(sentence):
                company = company or match["company"].rstrip(".,'’")
                title = title or match.groupdict().get("title")
                break
        if not title and (match := _ROLE_ALONE.search(sentence)):
            title = match["title"]
        if company and title:
            break
    if not company:
        name = " ".join(_SENDER_EXTRAS.sub(" ", sender).split())
        company = name if name and name.lower() not in _BOARDS and "." not in name else None
    return company, title.strip(" ,:-") if title else None
