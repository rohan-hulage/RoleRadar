"""Reads what an email says about a job application, with plain rules.

An email counts only if one sentence clearly states a status and the company is named.
Otherwise it is ignored, because a wrong status is worse than a missing one.
"""

import email
import email.policy
import html
import re
from datetime import date
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime

from roleradar.applications import EmailUpdate, same_company
from roleradar.sources.boards import html_to_text

# Gmail search for emails that may be about an application. Braces mean "any of these".
# Your own replies are not news, and job alerts are read separately.
QUERY = (
    "{subject:application subject:applying subject:applied subject:interview subject:candidacy subject:candidature"
    ' subject:"offer letter" subject:"your interest in" "your application" "thank you for applying" "other candidates"'
    ' "not been selected" "not been shortlisted"}'
    " -in:sent -from:jobalerts-noreply@linkedin.com -category:promotions newer_than:60d"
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
        r"\b(?:thank(?:s| you)(?: (?:so|very) much)? for (?:applying|(?:(?:submitting|completing) )?your (?:recent )?application)"
        r"|application (?:(?:was|has been|is) )?(?:successfully )?(?:sent|received|submitted)"
        r"|your application (?:for|to) [^.!?]{2,90}? (?:was|has been) (?:successfully )?(?:received|submitted)"
        r"|currently reviewing your application"
        r"|(?:have|we've) (?:successfully )?received your application|(?:have )?successfully applied)\b", re.I)),
]  # fmt: skip
# "If you are selected, we will invite you to an interview" says nothing about you yet.
_MAYBE = re.compile(r"\b(?:if|should|may|might|whether|once|in case|when)\b", re.I)

_NAME = r"(?P<company>[A-Z0-9][\w&.'’+-]*(?: (?:[A-Z0-9][\w&.'’+-]*|of|and|&)){0,5})"
_ROLE = (
    r"(?:the |our )?(?:(?:position|role|post) of )?(?P<title>[A-Z][^.!?\n]{2,80}?)(?: (?:role|position|opening|opportunity|job))?(?: here)?"
)
_SUBJECTS = [
    re.compile(rf"(?i:applying (?:for|to)) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:application (?:to|for)) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:interest in) {_ROLE} (?:at|with) {_NAME}"),
    re.compile(rf"(?i:applying to) {_NAME}; (?P<title>[A-Z].{{2,80}})$"),
    re.compile(
        rf"(?i:application was sent to|items were sent to|applying (?:to|at|with)|application (?:to|at|with)|interest in) {_NAME}"
    ),
]
_TITLES = [
    re.compile(
        r"(?:for|to|in) (?:the |our )?(?:(?:position|role) of )?(?P<title>[A-Z](?:(?! for | to )[^.!?\n]){2,80}?)"
        r" (?:role|position|opening)\b"
    ),
    # "for the post of Cloud Engineer through our portal", "your application for Cloud Engineer has been received"
    re.compile(
        r"(?:\b(?:position|role|post) of|(?i:application for)) (?:an? )?(?P<title>[A-Z][^.!?\n]{2,80}?)"
        r"(?= (?:at|with|through|via|for|on|here|has|have|was|is|received|and (?:thank|we|are|your))\b|[,;(.!?]|$)"
    ),
    re.compile(r"(?i:applying|application)\b[^.!?]* as an? (?P<title>[A-Z][^.!?\n]{2,80}?)(?= (?:at|with)\b|[,;(.!?]|$)"),
    re.compile(r"(?i:position|role): (?:[\w-]*\d{4,} +- +)?(?P<title>[A-Z][^.!?\n]{2,80}?)(?=[.!?]|$)"),
    re.compile(r"^Indeed Application: (?P<title>.{3,80})$"),
    re.compile(r"(?i:application) / (?P<title>[A-Z][^/]{2,80})$"),
]
_LABELLED_TITLE = re.compile(r"^(?:(?:position|job|role) title|position|role) *[:\n]\s*(?P<title>\w.{2,80})$", re.I | re.M)
# "Acme Hiring Team" and "Acme Careers" name the company. "no-reply" and "Talent Team" do not.
_SENDER_EXTRAS = re.compile(
    r"\b(?:hiring|recruiting|recruitment|talent|careers?|jobs?|team|acquisition|hr|human resources|notifications?"
    r"|people|via .*|at|from|the|no-?reply|do not reply)\b|[|,()@-]", re.I
)  # fmt: skip
_BOARDS = {"linkedin", "naukri", "indeed", "greenhouse", "lever", "ashby", "workday", "smartrecruiters", "workable", "icims"}
_SHARED_HOSTS = {"gmail", "googlemail", "google", "outlook", "hotmail", "live", "yahoo", "icloud", "zoom", "calendly"}
_INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\u034f\u00ad\ufeff]")
# Some templates forget the space after a sentence: "at Acme.We have received".
_MISSING_SPACE = re.compile(r"(?<=[a-z][.!?])(?=(?:We|Our|If|Your|You|Thanks?|The|This|Please|In|Kind|Best|Due)\b)")


def read_update(message: bytes) -> EmailUpdate | None:
    parsed = email.message_from_bytes(message, policy=email.policy.default)
    try:
        sender, address = parseaddr(str(parsed["From"] or ""))
        # The plain version of Indeed's email leaves out the company.
        indeed = address.lower().endswith("@indeed.com")
        body = parsed.get_body(preferencelist=("html", "plain") if indeed else ("plain", "html"))
        text = body.get_content() if body else ""
        if body and body.get_content_subtype() == "html":
            text = html_to_text(text).replace("\n", "\n\n")  # Each line there is a paragraph of its own.
        text, subject = _clean(text[:40_000]), _clean(str(parsed["Subject"] or ""))
        received = min(parsedate_to_datetime(str(parsed["Date"])).date(), date.today())
    except (LookupError, ValueError, TypeError):  # Unknown character set, or a missing or broken date.
        return None
    if _is_interview_invitation(parsed, subject):
        return _invitation(subject, address, text, received)
    # Quoted earlier emails are not news.
    text = re.split(r"\n\s*(?:On .{5,80} wrote:|-+ ?Original Message)", text[:20_000])[0]
    sentences = [subject, *_sentences(text)]
    state, quote = _state(sentences)
    company, title = _names(sentences, sender, address)
    if not state or not company:
        return None
    return EmailUpdate(state=state, company=company, title=title, quote=quote[:240].rstrip(":"), received=received)


def _clean(text: str) -> str:
    text = _INVISIBLE.sub("", html.unescape(text)).replace("\xa0", " ").replace("’", "'").replace("\r", "")
    return _MISSING_SPACE.sub(" ", text)


# ----- Calendar invitations -----


def _is_interview_invitation(message: EmailMessage, subject: str) -> bool:
    """A real invitation. A cancelled one and a reply to one have another method."""
    methods = {
        str(part.get_param("method", "")).upper() for part in message.walk() if part.get_content_type() == "text/calendar"
    }
    return "REQUEST" in methods and bool(re.search(r"\binterview\b", subject, re.I))


def _invitation(subject: str, address: str, text: str, received: date) -> EmailUpdate | None:
    """The company is the one whose address sent it."""
    owner = _owner(address)
    if not owner or owner in _SHARED_HOSTS:
        return None
    title = _LABELLED_TITLE.search(text)
    return EmailUpdate(
        state="interview",
        company=_spelled(owner, subject) or owner.capitalize(),
        title=_tidy(title["title"]) if title else None,
        quote=re.sub(r"\s*\(\S+@\S+\)$", "", subject)[:240],
        received=received,
    )


def _owner(address: str) -> str:
    """The name in an email address: "acme" in jobs@careers.acme.co.in, and in acme@myworkday.com."""
    name, _, host = address.lower().rpartition("@")
    if host == "myworkday.com":  # Employers write from their own name there.
        return name
    labels = host.split(".")[:-1]
    if len(labels) > 1 and labels[-1] in ("co", "com", "org", "net", "ac"):
        labels.pop()
    return labels[-1] if labels else ""


def _spelled(name: str, text: str) -> str | None:
    found = re.findall(rf"\b{re.escape(name)}\b", text, re.I) if name else []
    return next((word for word in found if word != name), found[0].capitalize() if found else None)


# ----- Words -----


def _sentences(text: str) -> list[str]:
    # A single line break is only wrapping. A blank line ends a sentence.
    blocks = re.split(r"\n\s*\n", text.replace("\r", ""))
    return [
        sentence.strip()
        for block in blocks
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(block.split()))
        if sentence.strip()
    ]


def _state(sentences: list[str]) -> tuple[str | None, str]:
    for state, pattern in _STATES:
        for sentence in sentences:
            if pattern.search(sentence) and (state == "applied" or not _MAYBE.search(sentence)):
                return state, sentence
    return None, ""


def _names(sentences: list[str], sender: str, address: str) -> tuple[str | None, str | None]:
    company = title = None
    for sentence in sentences:
        for pattern in _SUBJECTS:
            if match := pattern.search(sentence):
                company = company or re.sub(r"(?: (?:and|of|&))+$", "", match["company"].rstrip(".,'"))
                title = title or match.groupdict().get("title")
                break
        if not title:
            title = next((match["title"] for pattern in _TITLES if (match := pattern.search(sentence))), None)
        if company and title:
            break
    for part in sender.split(" @ "):  # "Acme @ icims", or "Jobs @ Acme"
        name = " ".join(_SENDER_EXTRAS.sub(" ", part).split())
        if not company and name and name.lower().split()[0] not in _BOARDS and not re.search(r"\.\w", name):
            company = name
    if not company and (owner := _owner(address)) not in _BOARDS:
        # An address alone could be a hiring service, so the email must name the company too. Workday's cannot.
        company = _spelled(owner, " ".join(sentences))
        company = company or (owner.capitalize() if address.lower().endswith("@myworkday.com") else None)
    title = _tidy(title) if title else None
    if company and title and same_company(company, title):  # "your application for Acme"
        title = None
    return company, title


def _tidy(title: str) -> str:
    """Without the employer's own number for the job."""
    return re.sub(r"\s*[-(#]+\s*(?:[A-Z]{0,3}-?)?\d[\d-]{4,}\)?$", "", title).strip(" ,:-")
