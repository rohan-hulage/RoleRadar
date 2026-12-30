"""Answers for application forms, from your resume, your settings and the answers you saved.

An answer is never guessed. First come your own answers, then rules that follow from your details.
What is left can go to Claude (see assistant.py), and the rest is left for you.
"""

import re
from collections.abc import Callable
from datetime import date
from functools import lru_cache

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
from roleradar.pay import plain_title
from roleradar.places import cities_in, in_india, is_in, state_of
from roleradar.profile import (
    current_job,
    education,
    from_resumes,
    home_places,
    years_as,
)
from roleradar.roles import SAME_KIND, kinds, role_fit
from roleradar.skills import find_skills, pattern

_LIVE = r"(?:do you (?:currently )?(?:live|reside)(?: in)?|are you (?:(?:currently|physically|presently) )*(?:(?:based|located|living|residing)(?: in)?|in)\b)"
_NOW = r"(?:(?:what|who) is )?(?:your )?(?:the name of your )?(?:current|present|most recent|latest)(?: or (?:most recent|last|previous|latest))?"
_PAY = r"(?:(?:annual|yearly|gross|total) )*(?:ctc|salary|compensation|package)(?: in)?(?: (?:lakhs?|lacs?|lpa|inr|rs|rupees|yearly|per (?:year|annum)|annual))*"
_ALL_OF_IT = r"(?: fixed (?:and |plus )?var(?:iable)?(?: (?:and )?stocks)?)?"  # Only the fixed part is another amount, so that is left for you.
_ONE_PART = re.compile(r"\b(?:fixed|base|basic|variable|bonus)\b", re.IGNORECASE)
_IS = r"(?:what (?:is|s) )?(?:(?:your|you|the|my) )?"  # "What is you Notice Period?" is a real question.
_SCHOOLS = r"(?:school|university|college|institut(?:e|ion))"
_UNIVERSITY = r"(?:name of )?(?:your )?university(?: name)?"
# Our name for a detail -> the labels that ask for it.
_FIELDS = {
    "Full name": r"(?:your |full |legal |candidate )*name",
    "First name": rf"{_IS}(?:legal |preferred )?(?:first|given) name|preferred name",
    "Last name": rf"{_IS}(?:legal |preferred )?(?:last|family) name|surname",
    "Email": r"(?:your )?e ?mail(?: address| id)?",
    "Phone": r"(?:your )?(?:mobile|phone|contact|telephone)(?: phone)?(?: number| no)?",
    "Country code": r"(?:phone |mobile |dial(?:ling|ing)? )?country code",
    "City": rf"{_IS}(?:current )?(?:location|city)(?: city| of residence)?|{_IS}place of residence(?: city)?"
    r"|where are you (?:currently )?(?:based|located|living)(?: out of)?(?: your current city(?: of residence)?)?"
    r"|(?:where|in (?:which|what) city) do you (?:currently )?(?:live|reside)|(?:in )?(?:which|what) city are you (?:currently )?(?:based|located|living|residing)(?: in)?",
    "State": rf"(?:current |your |home )?(?:state|province|region)(?: (?:or )?(?:state|province|region))*|(?:in )?(?:which|what) state {_LIVE}",
    "City and state": r"(?:in )?(?:(?:what|which|your|current|the) )*city (?:and )?state(?: (?:is|are|do) you.*)?",
    "Country": rf"(?:what is your )?(?:current )?country(?: region)?(?: of residence)?|(?:in )?(?:which|what) country {_LIVE}"
    r"|(?:in )?(?:which|what) (?:country )?region (?:are|would|will|do) you (?:be )?(?:currently )?(?:based|live|living|located|reside|working)(?: in| from)?"
    r"|(?:the )?country (?:where|in which) you (?:currently )?(?:live|reside|are (?:based|located))",
    "Address": r"(?:your )?(?:(?:full|home|current|residential|mailing|street|present) )*address(?: line 1)?",
    "Postal code": rf"{_IS}(?:(?:postal|zip|pin)(?: code)?|pincode|(?:zip postal|postal zip) code)(?: of your (?:primary |current )?residence)?",
    "LinkedIn": rf"{_IS}linked ?in(?: profile)?(?: url| link)?|if you have a linked ?in profile please share it(?: here)?",
    "GitHub": rf"{_IS}(?:\w+ )?git ?hub(?: profile| stack overflow)?(?: url| link)?|git ?hub \w+ any other links to your work",
    "Website": r"(?:your )?(?:personal )?(?:website|portfolio)(?: url| link)?",
    "Total years of experience": r"(?:what is )?(?:your )?total (?:years of )?(?:work |professional )*experience(?: in years)?"
    r"|(?:what is your )?(?:total|overall) years of (?:work |professional )*experience|(?:my )?total (?:work(?:ing)?|years?) experience(?: in years)?(?: is)?"
    r"|how many years of (?:full time |work |professional )*experience (?:do )?you have(?: (?:in )?(?:total|overall))?|years of experience total(?: amount)?"
    r"|how many (?:total )?years of (?:total |overall |work |professional )*experience (?:do )?you have|(?:work )?experience in years",
    "Current company": rf"(?:name of )?{_NOW}(?: payroll)? (?:company|employer|organi[sz]ation)(?: company)?(?: name)?|where (?:have|did) you (?:most recently |last )work(?:ed)?",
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
    "Notice period": rf"{_IS}(?:(?:current|official) )*notice period(?: in days)?|how long is (?:your|the official) notice period"
    r"|(?:if (?:an )?offer is extended )?how much notice period would you (?:require|need)|available to join in days"
    r"|how many days(?: s)? notice do you (?:need|have) to give(?: (?:to )?your (?:current )?employer)?(?: enter 0 if immediately available)?",
    # A form that asks for a monthly amount is left for you.
    "Current salary": rf"{_IS}(?:current|present) {_PAY}{_ALL_OF_IT}(?: (?:or )?last drawn {_PAY})?",
    "Expected salary": rf"{_IS}(?:expected|desired) {_PAY}(?: rate)?{_ALL_OF_IT}|{_IS}{_PAY} expectations?|(?:what are )?(?:your )?salary expectations?(?: (?:around|for|in) (?:the|this) (?:role|position|job))?",
    "Gender": r"(?:what is )?(?:your )?(?:gender|sex)(?: identity)?",
    "Skills": r"(?:your )?(?:(?:key|primary|main|technical|core|relevant) )*skills?(?: ?sets?)?",
}
# What stands before the question itself: "Please mention your notice period".
_LEAD_IN = re.compile(
    r"^(?:(?:please|kindly) )*(?:(?:share|state|mention|input|provide|specify|enter|select|indicate|confirm|choose|tell us|let us know) )?(?:with us )?"
)
# These are asked in many wordings. Your answer to one of them is your answer to the others.
_RIGHT = r"\b(?:authori[sz]ed|eligible|entitled|permitted|allowed) to (?:lawfully |legally )?work\b|\bright to work\b(?! support)|\bwork authori[sz]ation\b"
_VISA = r"\b(?:require|need)\w*\b.*\b(?:sponsor\w*|visa|work permit)\b"
_TOPICS = {
    "Do you have the legal right to work in your country?": _RIGHT,
    "Do you need a visa or sponsorship to work in your country?": _VISA,
    "How did you hear about this job?": r"\b(?:how|where) (?:did|have) you (?:first )?(?:hear|heard|learn|learned|find|found|come to know|get to know)\b",
    "When can you start?": r"\b(?:when|how soon) (?:can|could|would) you (?:be able to )?(?:start|join)\b|\bearliest (?:possible )?(?:(?:start|joining) )?date\b"
    r"|\bi can start(?: with \w+)? in\b",
    "Are you serving your notice period now?": r"\b(?:serving|already on|currently on)\b.*\bnotice\b",
    "Are you, or were you, a government official?": r"^(?!.*\b(?:relative|family|procurement|contract)\b).*\bgovernment (?:official|employee)\b",
    "Are you bound by a non-compete or similar agreement?": r"\bnon ?(?:compet|solicit)\w*|\bagreements? that may restrict\b",
    "Do you have a business or a job on the side?": r"\boutside business activit\w+\b",
}
# Asks which of the offered places you want to work in.
_WHERE = r"(?:in )?(?:which|what) (?:cities|locations?|city) are you (?:available to work(?: in)?|applying for)|(?:which|what) (?:city|location)(?: (?:city|location))? would you prefer to work in|(?:what is )?(?:your )?(?:(?:work|job|office) )?location preference|(?:what is )?(?:your )?preferred (?:work |job |office )?(?:location|city|office)"
_RIGHT_NAME, _VISA_NAME, _HEARD_NAME, _START_NAME, *_MORE = _TOPICS
_SCHOOL_NAMES = ("School", "University")
AGREE = "Agree to the privacy policy and terms that a form requires"
DETAIL_NAMES = [*(name for name in _FIELDS if name != "Country code"), *_TOPICS, AGREE]  # The code is part of your phone number.
YES_OR_NO = [_RIGHT_NAME, _VISA_NAME, *_MORE, AGREE]
_AGREE = re.compile(r"\b(?:i )?(?:agree|consent|accept|acknowledge)\b|\bprivacy\b|\bterms\b")
_NOTICE = re.compile(r"\bprivacy\b|\bdata (?:protection|transfer|privacy)\b|\bpersonal (?:data|information)\b|\bterms (?:and|of)\b|^i agree$")
# To agree to these is a decision of its own.
_MORE_THAN_A_NOTICE = re.compile(
    r"\b(?:arbitration|non ?disclosure|nda|confidential\w*|marketing|newsletters?|talent (?:pool|community)|other (?:job|position|role)s?|future"
    r"|sms|text messages?|whatsapp|video|audio|background|references?|ai|demographic)\b"
)
_SAYS_YES = re.compile(r"(?:yes|(?:i )?(?:agree|accept|consent|acknowledge|confirm)|i have (?:read|reviewed)|confirmed)\b.*")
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
_WHY = re.compile(
    r"^why (?!.*\b(?:leav\w+|left|gap|chang\w+)\b).*\b(?:join|work|apply|applying|interest\w*|role|position|us)\b"
    r"|\bwhy do you want to (?:join|work)\b|\bwhat (?:motivat\w+|makes you most interested|interests|excites|attracts)\b"
)
# Words after "in" that name no country.
_NO_COUNTRY = set(
    "a an my work country countries location locations region job role position employment future order one our addition accordance current previous in office full india".split()
)
_DATE_FORMAT = re.compile(r"\bd+[/.-]m+|\bm+[/.-]d+|yyyy", re.IGNORECASE)
_NOT_LISTED = re.compile(r"(?:others?|any other|none of (?:the above|these))(?: .*)?")
_NEVER = re.compile(r"(?:no|never|none|n a|i (?:have|was|am) (?:never|not))\b.*")
# Firms that check the books of others. Forms ask about them by name.
_AUDITORS = re.compile(r"\b(deloitte|kpmg|pwc|pricewaterhousecoopers|ernst|grant thornton)\b")
# The kinds of work whose years can be read from job titles, with the words that name them.
_WORK = {
    "cloud": set("cloud devops sre site reliability infrastructure platform aws".split()),
    "software": set("software backend back end full stack web".split()),
}
_WORK_TOO = set("engineering engineer development developer system systems administration administrator operations as field role".split())
_RELEVANT = set("relevant similar capacity this that these position job role amount please input working which me my".split())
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
    title: str = ""  # Of the job.
    matched: list[str] = []  # What the job asks for and your resume shows.


class Answers:
    """Answers the questions of one form. `think` is asked about the ones that no rule answers.

    With `drafts`, "Why do you want to join us?" gets a text made of your facts. Only for a form that you check yourself.
    """

    def __init__(self, known: Known, think: Callable[[list[Question]], dict[str, str]] | None = None, drafts: bool = False) -> None:
        self._known, self._think, self._drafts = known, think, drafts
        self._details = details_from(known.resume) if known.resume else {}
        self._thought: dict[str, str] = {}

    def prepare(self, questions: list[Question]) -> None:
        """Think about the questions without an answer, all at once."""
        open_ones = [q for q in questions if self._settled(q) is None and q.kind != "tick"]
        if self._think and open_ones:
            self._thought |= self._think(open_ones)

    def details(self) -> dict[str, str | None]:
        """What the agent gives for each detail that forms often ask for."""
        saved = {name: self._own_topic(name) for name in _TOPICS} | {name: self._own(name) for name in _FIELDS}
        return {name: saved.get(name) or self._known.saved.get(name) or self._details.get(name) for name in DETAIL_NAMES}

    def get(self, question: Question) -> str | None:
        """None if you have to answer it. With choices, the answer is one of them, word for word."""
        return self._settled(question) or self._thought.get(question.text) or (self._draft(question) if self._drafts else None)

    def is_introduction(self, question: Question) -> bool:
        """Your name or email, which nearly every form starts with."""
        return _field_of(question.text) in ("Full name", "First name", "Last name", "Email")

    def needs_look(self, question: Question) -> bool:
        """The answer was worked out or written for you, so read it before you send it."""
        return self._settled(question) is None and self.get(question) is not None

    def is_stated(self, value: str) -> bool:
        """Your resume or your own answers say this. Used to check what a site read from your resume."""
        words, digits = _bare(value), re.sub(r"\D", "", value)
        resume = self._known.resume
        stated = [*(resume.lines + resume.links if resume else []), *self._known.saved.values(), *filter(None, self._details.values())]
        if len(digits) >= 8 and len(digits) >= len(re.sub(r"\W", "", value)) - 2:
            return any(digits[-10:] in re.sub(r"\D", "", each) for each in stated)
        return len(words) > 3 and any(f" {words} " in f" {_bare(each)} " for each in stated)

    def _settled(self, question: Question) -> str | None:
        """What your own answers and the rules say."""
        if is_one_time(question.text):
            return None
        own = answer_for(question.text, self._known.saved)
        if own and "₹" in question.text:
            own = _pay_as_asked(own, question.text, question.options)
        if own and (offered := _offered(question, own)):
            return offered  # If the form does not list it, a rule may know its name there.
        text = _EXAMPLE.sub(" ", question.text)
        words = _in_words(text)
        if question.kind == "tick":
            return "yes" if question.required and _asks_to_agree(words) and self._agrees() else None
        if agree := _notice_choice(words, question):
            return agree if self._agrees() else None
        rules = (
            self._detail, self._topic, self._private, self._worked_here, self._working, self._place, self._experience,
            self._work, self._skills_used, self._adult,
        )  # fmt: skip
        for rule in rules:
            if (value := rule(text, words, question)) and (offered := _offered(question, value)):
                return offered
        return None

    def _agrees(self) -> bool:
        return self._known.saved.get(AGREE, "").lower().startswith("yes")

    def missing_detail(self, question: Question) -> str | None:
        """Our name for the detail that a question asks for and you have not given. All its wordings then need one answer."""
        words = _in_words(_EXAMPLE.sub(" ", question.text))
        name = _field_of(question.text) or _topic_of(words)
        if name in (_RIGHT_NAME, _VISA_NAME) and ("without" in words or not self._about_home(question.text)):
            return None
        if question.kind == "tick" or _notice_choice(words, question):
            name = AGREE if _asks_to_agree(words) or question.options else None
        return name if name and not self.details().get(name) else None

    # ----- Rules. Each gets the question as written, in plain words, and in full. -----

    def _detail(self, text: str, words: str, question: Question) -> str | None:
        name = _field_of(text)
        if name is None:
            return None
        if name in ("City", "State") and question.options:
            return self._where_offered(question.options, name)
        if name == "Country code":
            return _country_code(self._own("Phone") or self._details.get("Phone") or "", self._details.get("Country"))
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
        if value and name == "Notice period" and re.search(r"\bin days\b|\bhow many days\b", words) and (days := amount(value)) and days[1] == "days":
            return f"{days[0]:g}"
        return value

    def others(self, question: Question) -> list[str]:
        """What to look for next if a list does not have your college: your university, also under its older names."""
        name = _field_of(question.text)
        return self._schools(name)[1:] if name in _SCHOOL_NAMES else []

    def _where_offered(self, options: list[str], name: str) -> str | None:
        """Where you live, as closely as the form lists it: "Jaipur", "India", or "Other" in a list of other cities."""
        for each in dict.fromkeys([name, "State", "Country"]):
            if (place := self._own(each) or self._details.get(each)) and (offered := pick(options, place)):
                return offered
        others = [option for option in options if _NOT_LISTED.fullmatch(plain(option))]
        return others[0] if len(others) == 1 and any(map(cities_in, options)) else None

    def _schools(self, asked: str) -> list[str]:
        college, university = (self._own(name) or self._details.get(name) for name in ("School", "University"))
        names = {"School": [college] if college else [], "University": university_names(university) if university else []}
        found = [*names.pop(asked), *next(iter(names.values()))]
        return list(dict.fromkeys(found))

    def to_keep(self, typed: dict[str, str]) -> dict[str, str]:
        """What you typed on a form, for the next one. A university chosen for want of your college does not replace it."""
        kept, college = {}, self._own("School") or self._details.get("School")
        for asked, value in typed.items():
            if college and _field_of(asked) in _SCHOOL_NAMES:
                if "university" in value.lower() and plain(value) != plain(college):
                    kept["University"] = value
            elif not is_one_time(asked):
                kept[asked] = value
        return kept

    def _own(self, name: str) -> str | None:
        """What you saved for a detail, under our name for it or under a form's wording."""
        same = (answer for asked, answer in self._known.saved.items() if _field_of(asked) == name)
        return self._known.saved.get(name) or next(same, None)

    def _topic(self, text: str, words: str, question: Question) -> str | None:
        name = _topic_of(words)
        if name is None:
            return None
        about_a_country = name in (_RIGHT_NAME, _VISA_NAME)
        if about_a_country and not self._about_home(text):
            return None
        value = self._own_topic(name)
        if name == _HEARD_NAME and value and question.options:
            return _source(question.options, value)
        if name == _START_NAME and not value and not _DATE_FORMAT.search(text) and (notice := self._own("Notice period")):
            served = amount(notice)
            return notice if question.options or not served or not served[0] else f"After my notice period of {notice}"
        if "without" in words and about_a_country:  # "Can you work in India without sponsorship?"
            right, visa = (plain(self._own_topic(each) or "") for each in (_RIGHT_NAME, _VISA_NAME))
            return "Yes" if name == _RIGHT_NAME and right.startswith("yes") and visa.startswith("no") else None
        return value

    def _own_topic(self, name: str) -> str | None:
        return next((answer for asked, answer in self._known.saved.items() if _topic_of(plain(asked)) == name), None)

    def _about_home(self, text: str) -> bool:
        """The question is about India and you live there. Rules on working in another country are different."""
        text = _EXAMPLE.sub(" ", text)
        if self._details.get("Country") != "India":
            return False
        if in_india([text]):
            return True
        # "In the country of this job" names no country, but "in the United States" does.
        named = re.findall(r"\bin (?:(?:the|this|that|your|which|any|a|an) )*(\w+)|\b(?:visa|permit|sponsorship) for (?:the )?(\w+)", plain(text))
        abroad = re.search(r"\bU\.?S\.?A?\b|\bUK\b", text) or {word for pair in named for word in pair if word} - _NO_COUNTRY
        return not abroad and self._known.place is not None and in_india([self._known.place])

    def _private(self, _text: str, words: str, question: Question) -> str | None:
        """Where a form insists on an answer about you as a person, the agent takes the way out it offers."""
        if not PRIVATE.search(words) or not question.required:
            return None
        return next((option for option in question.options if DECLINE.fullmatch(plain(option))), None)

    def _worked_here(self, _text: str, words: str, question: Question) -> str | None:
        """ "No" if your resume does not name the company. If it does, the answer is yours."""
        words = words.replace("let us know", "")
        auditor = _AUDITORS.search(words)
        company, resume = auditor[1] if auditor else plain(self._known.company), self._known.resume
        asks = re.search(
            r"\b(?:previously|currently|ever|formerly|former|past|before)\b.*\b(?:work(?:ed|ing)? (?:for|at|with)|employed (?:by|at|with)|employee of|associated with|provided services to)\b", words
        ) or re.search(r"\b(?:work(?:ed|ing)? (?:for|at|with)|employed (?:by|at|with))\b.*\b(?:previously|before|in the past)\b", words)
        if not asks or not company or not resume or re.search(r"\b(?:relative|famil|friend|anyone|know|government|spouse)", words):
            return None
        if company not in words and not re.search(r"\b(?:for|at|with|by|of) (?:us|our company|this company)\b", words):
            return None
        if company.split()[0] in plain("\n".join(resume.lines)).split():
            return None
        never = [option for option in question.options if _NEVER.fullmatch(plain(option))]
        return never[0] if len(never) == 1 else "No"

    def _working(self, _text: str, words: str, question: Question) -> str | None:
        """Your resume gives a job that you have now."""
        if not re.fullmatch(r"are you (?:currently |presently )?(?:working|employed)|(?:what is )?your (?:current )?employment status", words):
            return None
        if not self._details.get("Current company"):
            return None
        return next((option for option in question.options if re.fullmatch(r"yes|(?:currently )?(?:employed|working)", plain(option))), None) or "Yes"

    def _place(self, text: str, words: str, question: Question) -> str | None:
        """Moving to, living in, or working from the office of a place."""
        if re.search(r"\b(?:shift|night|weekend|travel|assistance|support|help|package)\w*\b", words):
            return None
        if re.fullmatch(_WHERE, words):
            wanted = self._known.wanted.locations
            if question.many:
                suit = [option for option in question.options if any(is_in(option, place) for place in wanted)]
                return ", ".join(suit) or None
            here = [place for place in [self._known.place] if place and any(is_in(place, each) for each in wanted)]
            if not question.options:
                return ", ".join(place for place in wanted if here and is_in(here[0], place)) or None
            offered = (pick(question.options, city) for place in [*here, *wanted] for city in cities_in(place) or [place])
            return next(filter(None, offered), None)
        named, home = cities_in(text), self._details.get("City")
        there = named[0] if named else self._known.place
        moving = re.search(r"\b(?:relocat\w+|willing to move)\b", words)
        if home and named and not moving and re.search(rf"{_LIVE}(?: \w+)?$", words):
            return "Yes" if home in named else "No"
        office = re.search(r"\b(?:on ?site|hybrid|wfo|in office|in person|(?:from|in|at|to) (?:the |our )?(?:\w+ )?office)\b", words)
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

    def _work(self, _text: str, words: str, question: Question) -> str | None:
        """Years of one kind of work, or of work like this job, from the titles and dates of your jobs."""
        resume, title = self._known.resume, self._known.title
        if resume is None or not re.search(r"\bexperience\b", words) or not (question.options or re.search(r"\b(?:how many|years?|total)\b", words)):
            return None
        about = set(words.split()) - _SMALL_WORDS
        if re.search(r"\brelevant\b|\bsimilar\b", words) and title and not about - _RELEVANT:
            years = years_as(resume, lambda past: role_fit(past, title) >= SAME_KIND, date.today())
        elif kind := next((kind for kind, names in _WORK.items() if about & names and not about - names - _WORK_TOO), None):
            years = years_as(resume, lambda past: kind in kinds(past), date.today())
        else:
            return None
        if years < 1:
            return None
        return f"{years:g} years" if question.options else str(int(years))

    def _skills_used(self, _text: str, words: str, question: Question) -> str | None:
        """ "Which clouds have you worked with?" Only what your resume shows. One is chosen only if no other is shown."""
        resume = self._known.resume
        if resume is None or not re.match(r"(?:which|what)\b.*\b(?:used?|work(?:ed|ing)?|comfortable|proficient|experience\w*|familiar|know)\b", words):
            return None
        shown = [o for o in question.options if (skills := find_skills(o)) and all(find_evidence(resume, skill) for skill in skills)]
        return ", ".join(shown) if question.many or len(shown) == 1 else None

    def _draft(self, question: Question) -> str | None:
        """Why you want this job, in words that claim nothing beyond your resume and the job posting."""
        resume, title, company = self._known.resume, self._known.title, self._known.company
        skills = [skill for skill in self._known.matched if not re.search(r"degree|phd|certified|years", skill, re.IGNORECASE)][:4]
        words = _in_words(question.text)
        if question.options or question.kind == "tick" or not (_WHY.search(words) or words == f"why {plain(company)}") or not (resume and title and skills):
            return None
        listed = skills[0] if len(skills) == 1 else f"{', '.join(skills[:-1])} and {skills[-1]}"
        now = current_job(resume)
        close = f" It is close to the work I do now as {now[0]} at {now[1]}." if now and role_fit(now[0], title) >= SAME_KIND else ""
        return (
            f"I am interested in the {plain_title(title)} role because it asks for {listed}, which I already work with.{close}"
            f" I would like to use this experience at {company}."
        )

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
    if skills := [skill for skill in from_resumes([resume]).skills if skill not in _DEGREES]:
        found["Skills"] = ", ".join(skills)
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


@lru_cache(maxsize=5000)
def _field_of(question: str) -> str | None:
    """The detail that a question asks for. Forms often add a note to it: "Notice period? If you left, say so"."""
    sentences = re.split(r"(?<=[?!])\s+|(?<=\w\.)\s+", _EXAMPLE.sub(" ", question).strip())
    asking = [sentence for sentence in sentences if "?" in sentence]
    if _ONE_PART.search(question) and not re.search(r"\bvar", question, re.IGNORECASE):
        return None
    for each in [" ".join(sentences), sentences[0], *(asking if len(asking) == 1 else [])]:
        words = _in_words(each)
        for wording in (words, _LEAD_IN.sub("", words)):
            if name := next((name for name, labels in _FIELDS.items() if re.fullmatch(labels, wording)), None):
                return name
    return None


def _topic_of(words: str) -> str | None:
    if re.search(_VISA, words) and "without" not in words:
        return _VISA_NAME if not re.search(r"\b(?:authori[sz]ed|eligible|entitled|permitted) to work\b", words) else None
    return next((name for name, asks in _TOPICS.items() if name != _VISA_NAME and re.search(asks, words)), None)


def _asks_to_agree(words: str) -> bool:
    return bool(_AGREE.search(words)) and not _MORE_THAN_A_NOTICE.search(words)


def _notice_choice(words: str, question: Question) -> str | None:
    """The choice that accepts a privacy notice, if a required question asks for nothing more."""
    if not question.required or not question.options or not _NOTICE.search(words) or _MORE_THAN_A_NOTICE.search(words):
        return None
    yes = [option for option in question.options if _SAYS_YES.fullmatch(plain(option))]
    rest = [option for option in question.options if option not in yes and not _NEVER.fullmatch(plain(option))]
    return yes[0] if len(yes) == 1 and not rest else None


def _source(options: list[str], value: str) -> str | None:
    """Where you heard of the job. If that site is listed several times, its jobs page is meant."""
    if exact := pick(options, value):
        return exact
    named = [option for option in options if set(plain(value).split()) <= set(plain(option).split())]
    jobs = [option for option in named if re.search(r"\bjobs?\b", plain(option)) and not re.search(r"\b(?:ad|ads|post|message|recruiter)\b", plain(option))]
    others = [option for option in options if _NOT_LISTED.fullmatch(plain(option))]
    for found in (named, jobs, [] if named else others):
        if len(found) == 1:
            return found[0]
    return None


def _bare(text: str) -> str:
    return re.sub(r"^(?:https? )?(?:www )?", "", plain(text))


def _offered(question: Question, value: str) -> str | None:
    if question.kind == "tick":
        return value if value.lower() in ("yes", "no") else None
    if question.many and set(value.split(", ")) <= set(question.options):
        return value
    return pick(question.options, value) if question.options else value


def _country_code(phone: str, country: str | None) -> str | None:
    if code := re.match(r"\+(?:\d{1,3}(?=[\s().-])|(?:91|1)(?=\d{10}$))", phone):
        return code[0]
    return "+91" if country == "India" and "+" not in phone and len(re.sub(r"\D", "", phone)) == 10 else None


def _pay_as_asked(value: str, text: str, options: list[str]) -> str | None:
    """Your saved salary in the unit the form asks for. Other currencies are given as you wrote them."""
    if re.search(r"month", text, re.IGNORECASE):
        return None
    found = amount(value)
    if found is None or re.search(r"[$€£]|usd|eur|gbp", value, re.IGNORECASE):
        return value
    number, unit = found
    lakhs = number if unit == "lakh" or number < 1000 else number / 100_000
    if "₹" in text and not re.search(r"lakh|lac|lpa", text, re.IGNORECASE):  # The box is for a plain number of rupees.
        return f"{lakhs * 100_000:.0f}"
    if options:
        return f"{lakhs:g} lakh" if re.search(r"lakh|lac|lpa", f"{text} {' '.join(options)}", re.IGNORECASE) else None
    return f"{lakhs:g}" if re.search(r"lakh|lac|lpa", text, re.IGNORECASE) else value
