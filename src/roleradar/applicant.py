"""Answers for application forms, from your resume, your settings and the answers you saved.

An answer is never guessed. First come your own answers, then rules that follow from your details.
What is left can go to Claude (see assistant.py), and the rest is left for you.
"""

import re
from collections.abc import Callable
from datetime import date

from pydantic import BaseModel

from roleradar.applications import answer_for
from roleradar.choices import (
    DECLINE,
    amount,
    is_one_time,
    pick,
    plain,
    university_names,
)
from roleradar.evidence import find_evidence, find_years, skill_years
from roleradar.experience import years_asked
from roleradar.models import Preferences, Question, Resume, WorkMode
from roleradar.places import cities_in, in_india, is_in, state_of
from roleradar.profile import current_job, education, home_places
from roleradar.skills import find_skills, pattern

_LIVE = r"(?:do you (?:currently )?(?:live|reside)(?: in)?|are you (?:currently )?(?:based|located|living|residing)(?: in)?)"
_NOW = r"(?:(?:what|who) is )?(?:your )?(?:the name of your )?(?:current|present|most recent|latest)(?: or (?:most recent|last|previous|latest))?"
_PAY = r"(?:ctc|salary|compensation|package)(?: in)?(?: (?:lakhs?|lacs?|lpa|inr|rs|rupees|yearly|per (?:year|annum)|annual))*"
_SCHOOLS = r"(?:school|university|college|institut(?:e|ion))"
_UNIVERSITY = r"(?:name of )?(?:your )?university(?: name)?"
# Our name for a detail -> the labels that ask for it.
_FIELDS = {
    "Full name": r"(?:your |full |legal |candidate )*name",
    "First name": r"(?:legal |your |preferred )?(?:first|given) name",
    "Last name": r"(?:legal |your |preferred )?(?:last|family) name|surname",
    "Email": r"(?:your )?e ?mail(?: address| id)?",
    "Phone": r"(?:your )?(?:mobile|phone|contact|telephone)(?: phone)?(?: number| no)?",
    "City": r"(?:what is )?(?:your )?(?:current )?(?:location|city)(?: city)?|where are you (?:currently )?(?:based|located)",
    "State": rf"(?:current |your |home )?(?:state|province|region)(?: (?:or )?(?:state|province|region))*|(?:in )?(?:which|what) state {_LIVE}",
    "City and state": r"(?:in )?(?:(?:what|which|your|current|the) )*city (?:and )?state(?: (?:is|are|do) you.*)?",
    "Country": rf"(?:what is your )?(?:current )?country(?: region)?(?: of residence)?|(?:in )?(?:which|what) country {_LIVE}",
    "Address": r"(?:your )?(?:(?:full|home|current|residential|mailing|street|present) )*address(?: line 1)?",
    "Postal code": r"(?:your )?(?:(?:postal|zip|pin)(?: code)?|pincode|zip postal code)",
    "LinkedIn": r"(?:your )?linked ?in(?: profile)?(?: url| link)?",
    "GitHub": r"(?:your )?git ?hub(?: profile)?(?: url| link)?",
    "Website": r"(?:your )?(?:personal )?(?:website|portfolio)(?: url| link)?",
    "Total years of experience": r"(?:what is )?(?:your )?total (?:years of )?(?:work |professional )*experience(?: in years)?"
    r"|(?:what is your )?(?:total|overall) years of (?:work |professional )*experience"
    r"|how many (?:total )?years of (?:total |overall |work |professional )*experience (?:do )?you have",
    "Current company": rf"(?:name of )?{_NOW} (?:company|employer|organi[sz]ation)(?: name)?|where (?:have|did) you (?:most recently |last )work(?:ed)?",
    "Current title": rf"{_NOW} (?:job |work )?(?:title|role|designation|position)|designation",
    "Highest education": r"(?:what is )?(?:your |the )?highest (?:(?:level of|completed|educational) )*(?:education|degree|qualification)"
    r"(?: you have)?(?: (?:completed|obtained|achieved|attained|received|earned))?",
    "University": _UNIVERSITY,
    "School": rf"(?!{_UNIVERSITY}$)(?:name of )?(?:your )?{_SCHOOLS}(?: (?:or |and )?{_SCHOOLS})*(?: name)?",
    "Degree": r"(?:your )?degree(?: type| name)?",
    "Field of study": r"(?:your )?(?:discipline|major|field of study|speciali[sz]ation)",
    "Education start month": r"education start (?:date )?month",
    "Education start year": r"education start (?:date )?year",
    "Education end month": r"education end (?:date )?month",
    "Education end year": r"education end (?:date )?year|(?:year of )?graduation(?: year)?",
    "Notice period": r"(?:what is )?(?:your )?(?:(?:current|official) )*notice period(?: in days)?|how long is (?:your|the official) notice period",
    # A form that asks for a monthly amount is left for you.
    "Current salary": rf"(?:what is )?(?:your )?(?:current|present) {_PAY}(?: (?:or )?last drawn {_PAY})?",
    "Expected salary": rf"(?:what is )?(?:your )?(?:expected|desired) {_PAY}|(?:what are )?(?:your )?salary expectations?(?: (?:around|for|in) (?:the|this) (?:role|position|job))?",
    "Gender": r"(?:what is )?(?:your )?(?:gender|sex)(?: identity)?",
}
# These are asked in many wordings. Your answer to one of them is your answer to the others.
_RIGHT = r"\b(?:authori[sz]ed|eligible|entitled|permitted|allowed) to work\b|\bright to work\b(?! support)|\bwork authori[sz]ation\b"
_VISA = r"\b(?:require|need)\w*\b.*\b(?:sponsor\w*|visa|work permit)\b"
_TOPICS = {
    "Do you have the legal right to work in your country?": _RIGHT,
    "Do you need a visa or sponsorship to work in your country?": _VISA,
    "How did you hear about this job?": r"\b(?:how|where) did you (?:first )?(?:hear|learn|find|come to know|get to know)\b",
    "When can you start?": r"\bwhen (?:can|could|would) you (?:be able to )?(?:start|join)\b|\bearliest (?:start|joining) date\b",
}
# Asks which of the offered places you want to work in.
_WHERE = r"(?:what is )?(?:your )?(?:(?:work|job|office) )?location preference|(?:what is )?(?:your )?preferred (?:work |job |office )?(?:location|city|office)"
_RIGHT_NAME, _VISA_NAME, *_ = _TOPICS
_SCHOOL_NAMES = ("School", "University")
AGREE = "Agree to the privacy policy and terms that a form requires"
DETAIL_NAMES = [*_FIELDS, *_TOPICS, AGREE]
YES_OR_NO = [_RIGHT_NAME, _VISA_NAME, AGREE]
_AGREE = re.compile(r"\b(?:i )?(?:agree|consent|accept|acknowledge)\b|\bprivacy\b|\bterms\b")
# About you as a person, so never worked out from anything else.
PRIVATE = re.compile(
    r"\b(?:gender|sex|sexual orientation|transgender|pronouns?|race|racial|ethnic\w*|hispanic|latin[oax]|veteran|disabilit\w+|religio\w+"
    r"|caste|marital|pregnan\w+|lgbt\w*)\b"
)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?(?:\d[\s().-]{0,3}){9,13}\d")
_PROFILES = {
    "LinkedIn": re.compile(r"(?:https?://)?(?:www\.)?(linkedin\.com/in/[\w%-]+)", re.IGNORECASE),
    "GitHub": re.compile(r"(?:https?://)?(?:www\.)?(github\.com/[\w-]+)", re.IGNORECASE),
}
_DEGREES = ["PhD", "Master's degree", "Bachelor's degree"]
_EXAMPLE = re.compile(r"\((?:e\.?\s?g|for example|ex\b|such as).*?\)", re.IGNORECASE)
# Words that add nothing to "Do you have 3 years of experience with Python?"
_SMALL_WORDS = set(
    "a an the of in with and or on for do you have had has got any some your what is are how many much years year yrs experience"
    " using working worked work hands at least minimum more than over plus total professional commercial proven prior"
    " number strong good solid knowledge familiar familiarity".split()
)


class Known(BaseModel):
    """Everything an answer about one job may be based on."""

    resume: Resume | None = None
    saved: dict[str, str] = {}  # Your own answers, by question.
    wanted: Preferences = Preferences()  # Where and how you want to work.
    company: str = ""
    place: str | None = None


class Answers:
    """Answers the questions of one form. `think` is asked about the ones that no rule answers."""

    def __init__(self, known: Known, think: Callable[[list[Question]], dict[str, str]] | None = None) -> None:
        self._known, self._think = known, think
        self._details = details_from(known.resume) if known.resume else {}
        self._thought: dict[str, str] = {}

    def prepare(self, questions: list[Question]) -> None:
        """Think about the questions without an answer, all at once."""
        open_ones = [q for q in questions if self.get(q) is None and q.kind != "tick"]
        if self._think and open_ones:
            self._thought |= self._think(open_ones)

    def details(self) -> dict[str, str | None]:
        """What the agent gives for each detail that forms often ask for."""
        saved = {name: self._own_topic(name) for name in _TOPICS} | {name: self._own(name) for name in _FIELDS}
        return {name: saved.get(name) or self._known.saved.get(name) or self._details.get(name) for name in DETAIL_NAMES}

    def get(self, question: Question) -> str | None:
        """None if you have to answer it. With choices, the answer is one of them, word for word."""
        if is_one_time(question.text):
            return None
        if own := answer_for(question.text, self._known.saved):
            return _offered(question, own)
        text = _EXAMPLE.sub(" ", question.text)
        words = _in_words(text)
        if question.kind == "tick":
            agreed = self._known.saved.get(AGREE, "") if question.required and _AGREE.search(words) else ""
            return "yes" if agreed.lower().startswith("yes") else None
        for rule in (self._detail, self._topic, self._private, self._worked_here, self._place, self._experience, self._adult):
            if (value := rule(text, words, question)) and (offered := _offered(question, value)):
                return offered
        return self._thought.get(question.text)

    def missing_detail(self, question: Question) -> str | None:
        """Our name for the detail that a question asks for and you have not given. All its wordings then need one answer."""
        words = _in_words(_EXAMPLE.sub(" ", question.text))
        name = _field_of(words) or _topic_of(words)
        if name in (_RIGHT_NAME, _VISA_NAME) and ("without" in words or not self._about_home(words)):
            return None
        if question.kind == "tick":
            name = AGREE if _AGREE.search(words) else None
        return name if name and not self.details().get(name) else None

    # ----- Rules. Each gets the question as written, in plain words, and in full. -----

    def _detail(self, text: str, words: str, question: Question) -> str | None:
        name = _field_of(words)
        if name is None:
            return None
        if name in _SCHOOL_NAMES:
            schools = self._schools(name)
            return next((school for school in schools if pick(question.options, school)), None) if question.options else next(iter(schools), None)
        value = self._own(name) or self._details.get(name)
        if name == "Degree" and question.options and not pick(question.options, value or ""):
            return self._own(name) or self._details.get("Highest education")  # "Bachelor's degree" for "BE".
        if name == "Total years of experience" and question.options:
            years = self._years()
            return f"{value} years" if self._own(name) or years is None else f"{years:g} years"
        if value and name in ("Current salary", "Expected salary"):
            return _pay_as_asked(value, text, question.options)
        if value and name == "Notice period" and "in days" in words and (days := amount(value)) and days[1] == "days":
            return f"{days[0]:g}"
        return value

    def others(self, question: Question) -> list[str]:
        """What to look for next if a list does not have your college: your university, also under its older names."""
        name = _field_of(_in_words(question.text))
        return self._schools(name)[1:] if name in _SCHOOL_NAMES else []

    def _schools(self, asked: str) -> list[str]:
        college, university = (self._own(name) or self._details.get(name) for name in ("School", "University"))
        names = {"School": [college] if college else [], "University": university_names(university) if university else []}
        found = [*names.pop(asked), *next(iter(names.values()))]
        return list(dict.fromkeys(found))

    def to_keep(self, typed: dict[str, str]) -> dict[str, str]:
        """What you typed on a form, for the next one. A university chosen for want of your college does not replace it."""
        kept, college = {}, self._own("School") or self._details.get("School")
        for asked, value in typed.items():
            if college and _field_of(_in_words(asked)) in _SCHOOL_NAMES:
                if "university" in value.lower() and plain(value) != plain(college):
                    kept["University"] = value
            elif not is_one_time(asked):
                kept[asked] = value
        return kept

    def _own(self, name: str) -> str | None:
        """What you saved for a detail, under our name for it or under a form's wording."""
        same = (answer for asked, answer in self._known.saved.items() if re.fullmatch(_FIELDS[name], plain(_EXAMPLE.sub(" ", asked))))
        return self._known.saved.get(name) or next(same, None)

    def _topic(self, text: str, words: str, question: Question) -> str | None:
        name = _topic_of(words)
        if name is None:
            return None
        about_a_country = name in (_RIGHT_NAME, _VISA_NAME)
        if about_a_country and not self._about_home(words):
            return None
        value = self._own_topic(name)
        if "without" in words and about_a_country:  # "Can you work in India without sponsorship?"
            right, visa = (plain(self._own_topic(each) or "") for each in (_RIGHT_NAME, _VISA_NAME))
            return "Yes" if name == _RIGHT_NAME and right.startswith("yes") and visa.startswith("no") else None
        return value

    def _own_topic(self, name: str) -> str | None:
        return next((answer for asked, answer in self._known.saved.items() if _topic_of(plain(asked)) == name), None)

    def _about_home(self, words: str) -> bool:
        """The question is about India and you live there. Rules on working in another country are different."""
        if self._details.get("Country") != "India":
            return False
        if in_india([words]):
            return True
        named = re.search(r"\b(?:work|working|support|job|employment|visa|permit|sponsorship)\b(?: \w+){0,3} (?:in|for) (?:the |this |your )?(\w+)", words)
        generic = {"country", "location", "region", "job", "role", "position", "employment", "future", "our", "which"}
        return (named is None or named[1] in generic) and self._known.place is not None and in_india([self._known.place])

    def _private(self, _text: str, words: str, question: Question) -> str | None:
        """Where a form insists on an answer about you as a person, the agent takes the way out it offers."""
        if not PRIVATE.search(words) or not question.required:
            return None
        return next((option for option in question.options if DECLINE.fullmatch(plain(option))), None)

    def _worked_here(self, _text: str, words: str, _question: Question) -> str | None:
        """ "No" if your resume does not name the company. If it does, the answer is yours."""
        company, resume = plain(self._known.company), self._known.resume
        asks = re.search(
            r"\b(?:previously|currently|ever|formerly|former|past|before)\b.*\b(?:work(?:ed|ing)? (?:for|at|with)|employed (?:by|at|with)|employee of)\b", words
        ) or re.search(r"\b(?:work(?:ed|ing)? (?:for|at|with)|employed (?:by|at|with))\b.*\b(?:previously|before|in the past)\b", words)
        if not asks or not company or not resume or re.search(r"\b(?:relative|famil|friend|anyone|know|government|spouse)", words):
            return None
        if company not in words and not re.search(r"\b(?:for|at|with|by|of) (?:us|our company|this company)\b", words):
            return None
        return "No" if company.split()[0] not in plain("\n".join(resume.lines)).split() else None

    def _place(self, text: str, words: str, question: Question) -> str | None:
        """Moving to, living in, or working from the office of a place."""
        if re.search(r"\b(?:shift|night|weekend|travel|assistance|support|help|package)\w*\b", words):
            return None
        if re.fullmatch(_WHERE, words):
            wanted = self._known.wanted.locations
            here = [place for place in [self._known.place] if place and any(is_in(place, each) for each in wanted)]
            offered = (pick(question.options, city) for place in [*here, *wanted] for city in cities_in(place) or [place])
            return next(filter(None, offered), None) if question.options else None
        named, home = cities_in(text), self._details.get("City")
        there = named[0] if named else self._known.place
        moving = re.search(r"\b(?:relocat\w+|willing to move)\b", words)
        office = re.search(r"\b(?:on ?site|hybrid|in office|in person|(?:from|in|at) (?:the |our )?(?:\w+ )?office)\b", words)
        asks = re.search(r"\b(?:willing|open|able|comfortable|ready|okay|ok|fine|happy|can you|are you|will you)\b", words)
        if asks and (moving or office) and there:
            mode = WorkMode.HYBRID if "hybrid" in words else WorkMode.ONSITE
            suits = any(is_in(there, place) for place in [*self._known.wanted.locations, *([home] if home else [])])
            return "Yes" if suits and (moving or mode in self._known.wanted.work_modes) else None
        if home and (re.search(_LIVE, words) or re.match(r"(?:currently )?based (?:out of|in|at)\b", words)):
            if named:
                return "Yes" if home in named else "No"
            return "Yes" if in_india([words]) and in_india([home]) else None
        return None

    def _experience(self, text: str, words: str, question: Question) -> str | None:
        """Years, or having used something, if your dated jobs show it. Not finding a skill is never a "No"."""
        resume, skills = self._known.resume, find_skills(text)
        if resume is None or not re.search(r"\b(?:experience|worked with|used|familiar|proficien\w+)\b", words):
            return None
        rest = text
        for skill in skills:
            rest = pattern(skill).sub(" ", rest)
        if {word for word in plain(rest).split() if not word.isdigit()} - _SMALL_WORDS:
            return None  # It asks for something more than these skills.
        years = min((skill_years(resume, skill, date.today()) or 0 for skill in skills), default=self._years() or 0)
        if re.search(r"\bhow many\b|\byears of experience (?:with|in|using)\b", words) and not re.match(r"do you|have you", words):
            shown = f"{years:g} years" if question.options else str(int(years))  # Whole years, never rounded up.
            return shown if years >= 1 else None
        if not re.match(r"(?:do|have|are) you\b", words):
            return None
        if asked := years_asked(text):
            return "Yes" if years >= asked.minimum else "No" if not skills and years else None
        return "Yes" if skills and all(find_evidence(resume, skill) for skill in skills) else None

    def _adult(self, _text: str, words: str, _question: Question) -> str | None:
        """A degree and a year of work show that you are over 18."""
        if not re.search(r"\b18 (?:years|or older|or over|or above)\b|\b(?:at least|over|above) 18\b", words):
            return None
        return "Yes" if self._details.get("Highest education") and (self._years() or 0) >= 1 else None

    def _years(self) -> float | None:
        return find_years(self._known.resume, date.today()).years if self._known.resume else None


def details_from(resume: Resume) -> dict[str, str]:
    """Contact details and other facts that the resume clearly states."""
    text, found = "\n".join(resume.lines), {}
    name = re.sub(r"\(.*?\)", "", resume.lines[0]).split("|")[0].strip()
    if 2 <= len(name.split()) <= 4 and re.fullmatch(r"[^\W\d_]+(?:[ .'’-]+[^\W\d_]+)*\.?", name):
        name = name.title() if name.isupper() else name
        first, _, last = name.partition(" ")
        found |= {"Full name": name, "First name": first, "Last name": last}
    if email := _EMAIL.search(text):
        found["Email"] = email[0]
    if phone := _PHONE.search(text):
        found["Phone"] = phone[0]
    if places := home_places(resume):
        found["City"] = places[0]
        if in_india(places):
            found["Country"] = "India"
        if state := state_of(places[0]):
            found |= {"State": state, "City and state": f"{places[0]}, {state}"}
    if (years := find_years(resume, date.today()).years) is not None:
        found["Total years of experience"] = str(int(years))  # Whole years, never rounded up.
    if job := current_job(resume):
        found |= {"Current title": job[0], "Current company": job[1]}
    if degree := next((degree for degree in _DEGREES if find_evidence(resume, degree)), None):
        found["Highest education"] = degree
    found |= education(resume)
    if "Degree" in found and (level := pick(_DEGREES, found["Degree"])):
        found.setdefault("Highest education", level)
    text = "\n".join([text, *resume.links])
    for site, link_pattern in _PROFILES.items():
        if link := link_pattern.search(text):
            found[site] = f"https://www.{link[1]}" if site == "LinkedIn" else f"https://{link[1]}"
    return found


def without_contact_details(resume: Resume) -> list[str]:
    """The lines of the resume without your name, email, phone number and profile links."""
    details = details_from(resume)
    names = [details[name] for name in ("Full name", "First name", "Last name") if name in details]
    hide = [_EMAIL, _PHONE, *_PROFILES.values(), *(re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE) for name in names)]
    lines = []
    for line in resume.lines:
        for each in hide:
            line = each.sub("", line)
        lines.append(line.strip(" |•·,"))
    return lines


def _in_words(text: str) -> str:
    return re.sub(r" ?\b(?:required|optional|if (?:any|available|applicable))\b", "", plain(text)).strip()


def _field_of(words: str) -> str | None:
    return next((name for name, labels in _FIELDS.items() if re.fullmatch(labels, words)), None)


def _topic_of(words: str) -> str | None:
    if re.search(_VISA, words) and "without" not in words:
        return _VISA_NAME if not re.search(r"\b(?:authori[sz]ed|eligible|entitled|permitted) to work\b", words) else None
    return next((name for name, asks in _TOPICS.items() if name != _VISA_NAME and re.search(asks, words)), None)


def _offered(question: Question, value: str) -> str | None:
    if question.kind == "tick":
        return value if value.lower() in ("yes", "no") else None
    return pick(question.options, value) if question.options else value


def _pay_as_asked(value: str, text: str, options: list[str]) -> str | None:
    """Your saved salary in the unit the form asks for. Other currencies are given as you wrote them."""
    if re.search(r"month", text, re.IGNORECASE):
        return None
    found = amount(value)
    if found is None or re.search(r"[$€£]|usd|eur|gbp", value, re.IGNORECASE):
        return value
    number, unit = found
    lakhs = number if unit == "lakh" or number < 1000 else number / 100_000
    if options:
        return f"{lakhs:g} lakh" if re.search(r"lakh|lac|lpa", f"{text} {' '.join(options)}", re.IGNORECASE) else None
    return f"{lakhs:g}" if re.search(r"lakh|lac|lpa", text, re.IGNORECASE) else value
