"""Asks Claude about the form questions that no rule answers, and checks every answer against your facts.

Claude sees your resume without your name, email, phone number and links, and gets no tools for that. What your facts do not
settle can then be looked up on the web, by a request that has nothing about you.
"""

import hashlib
import re
from collections.abc import Callable

from roleradar.applicant import (
    AGREE,
    PRIVATE,
    Known,
    details_from,
    without_contact_details,
)
from roleradar.applications import Applications
from roleradar.choices import plain
from roleradar.grounding import numbers_in
from roleradar.llm.base import FormReader, LLMError
from roleradar.models import FormAnswer, Question
from roleradar.safety import is_suspicious, suspicious_lines

MAX_QUESTIONS = 30
MAX_LOOK_UPS = 3  # Questions of one form. Web searches are slow, and limited by your plan.
MAX_ANSWER, MAX_DRAFT = 300, 1200
_WEB = "Found on the web. This is not about the candidate:"
# Your promises, your health and your past with the law are for you to state. So is money.
_YOURS = re.compile(
    r"\b(?:agree|consent|certif\w+|acknowledge\w*|attest|declar\w+|terms|privacy|signature|criminal|convict\w*|felony|offen[cs]e"
    r"|health|medical|vaccin\w+|accommodation|disab\w+|government|procurement|independence|conflict of interest|non ?compete|salary|ctc|compensation"
    r"|citizen\w*|national(?:ity)?|resident|sanction\w*|export|immigration|lawsuit|litigation"
    r"|authori[sz]ed to work|right to work|visa|sponsor\w*|passport|aadhaar|pan (?:card|number)|date of birth|age)\b"
)
_ABOUT_SKILLS = re.compile(r"\b(?:experience\w*|worked|used|familiar|skills?|knowledge|proficien\w+)\b")
# "Are you employed by a company of the Acme group?" can only be answered from your own facts, whatever the web says.
_ABOUT_YOU = re.compile(r"\b(?:you|your|i|my)\b")
_PERSONAL_ANSWERS = re.compile(r"\b(?:name|email|e mail|phone|mobile|address|postal|pin|zip|linkedin|github|website)\b")

Report = Callable[[str, str], None]


class Assistant:
    """Answers are remembered, so the same question is thought about once for each company and resume."""

    def __init__(self, reader: FormReader, memory: Applications, report: Report, drafts: bool) -> None:
        # Texts in your own voice are written only for forms that you check before they are sent.
        self._reader, self._memory, self._report, self._drafts = reader, memory, report, drafts

    def think(self, known: Known, questions: list[Question]) -> dict[str, str]:
        facts, found, unseen = facts_about(known), {}, []
        for question in filter(may_be_asked, questions):
            remembered = self._memory.thought(_key(facts, known.company, question))
            if remembered is None:
                unseen.append(question)
            else:
                found[question.text] = remembered
        if unseen:
            self._report("think", f"Asking Claude about {len(unseen)} questions.")
            asked = unseen[:MAX_QUESTIONS]
            try:
                found |= self._ask(facts, "", known.company, asked)
            except LLMError as error:
                self._report("think", str(error))
                return self._usable(found, facts)
            general = [question for question in asked if question.text not in found and not _ABOUT_SKILLS.search(plain(question.text))]
            try:
                found |= self._look_up(facts, known.company, general[:MAX_LOOK_UPS]) if general else {}
            except LLMError as error:
                self._report("look up", str(error))
                asked = [question for question in asked if question not in general]  # The others are looked up next time.
            for question in asked:
                self._memory.remember_thought(_key(facts, known.company, question), found.get(question.text) or FormAnswer(number=0))
        return self._usable(found, facts)

    def _ask(self, facts: str, web: str, company: str, questions: list[Question]) -> dict[str, FormAnswer]:
        """The answers that passed the check, by question."""
        proposed = {answer.number: answer for answer in self._reader.answer_form(f"{facts}{web}", company, questions)}
        checked = {q.text: check(proposed[i], q, facts, web) for i, q in enumerate(questions, start=1) if i in proposed}
        return {text: answer for text, answer in checked.items() if answer}

    def _look_up(self, facts: str, company: str, questions: list[Question]) -> dict[str, FormAnswer]:
        """Look for public facts first, and then answer with them and yours."""
        self._report("look up", f"Searching the web for {len(questions)} questions. Nothing about you is sent.")
        notes = [note for note in self._reader.look_up(company, questions) if not is_suspicious(f"{note.text} {note.quote}")]
        for note in notes:
            self._report("look up", f'{note.text} ("{note.quote}", {note.url})')
        helped = [question for i, question in enumerate(questions, start=1) if any(note.number == i for note in notes)]
        if not helped:
            return {}
        return self._ask(facts, "\n".join(["", _WEB, *(f"{note.text} {note.quote}" for note in notes)]), company, helped)

    def _usable(self, found: dict[str, FormAnswer], facts: str) -> dict[str, str]:
        usable = {text: answer for text, answer in found.items() if answer.answer and (self._drafts or not answer.draft)}
        for text, answer in usable.items():
            said = "Your details say" if _has(facts, answer.quote) else "The web says"
            why = "A draft for you to check" if answer.draft else f'{said} "{answer.quote}"'
            self._report("answer", f"{text} → {answer.answer} ({why}.)")
        return {text: answer.answer for text, answer in usable.items() if answer.answer}


def may_be_asked(question: Question) -> bool:
    words = plain(question.text)
    return bool(words) and question.kind != "tick" and not (_YOURS.search(words) or PRIVATE.search(words) or is_suspicious(question.text))


def facts_about(known: Known) -> str:
    """All that Claude is told about you."""
    if known.resume is None:
        return ""
    details, wanted = details_from(known.resume), known.wanted
    stated = {
        "Lives in": details.get("City and state") or details.get("City"),
        "Country": details.get("Country"),
        "Wants to work in": ", ".join(wanted.locations),
        "Accepts": ", ".join(wanted.work_modes),
        "Total years of experience": details.get("Total years of experience"),
    }
    lines = [f"{name}: {value}" for name, value in stated.items() if value]
    for asked, answer in known.saved.items():
        words = plain(asked)
        if asked != AGREE and not (_YOURS.search(words) or PRIVATE.search(words) or _PERSONAL_ANSWERS.search(words)):
            lines.append(f"{asked} {answer}")
    resume, unsafe = without_contact_details(known.resume), suspicious_lines(known.resume.lines)
    return "\n".join([*lines, "Resume:", *(line for i, line in enumerate(resume) if i not in unsafe and line)])


def check(answer: FormAnswer, question: Question, facts: str, web: str = "") -> FormAnswer | None:
    """Keep an answer only if your facts back it, or the web if it is not about you. A draft may only use known numbers."""
    text = (answer.answer or "").strip()
    if not text or len(text) > (MAX_DRAFT if answer.draft else MAX_ANSWER):
        return None
    if question.options:
        text = next((option for option in question.options if plain(option) == plain(text)), "")
        if not text or answer.draft:
            return None
        if plain(text).split()[0] == "no" and _ABOUT_SKILLS.search(plain(question.text)):
            return None  # That a resume does not mention something does not mean "No".
    elif numbers_in(text) - numbers_in(facts + web) or _years_claimed(text) - _years_claimed(facts):
        return None
    if answer.draft:
        return answer.model_copy(update={"answer": text}) if question.kind in ("text", "long") else None
    backed = _has(facts, answer.quote) or (_has(web, answer.quote) and not _ABOUT_YOU.search(plain(question.text)))
    return answer.model_copy(update={"answer": text}) if backed else None


def _has(text: str, quote: str) -> bool:
    return len(plain(quote)) >= 3 and f" {plain(quote)} " in f" {plain(text)} "


def _years_claimed(text: str) -> set[float]:
    """The numbers of years, so that "20 minutes" in a resume never backs "20 years"."""
    stated = re.findall(r"Total years of experience: (\d+)|(\d+(?:\.\d+)?|[a-z]+)\s*\+?\s*(?:years?|yrs?)\b", text, re.IGNORECASE)
    return {number for pair in stated for number in numbers_in(" ".join(pair))}


def _key(facts: str, company: str, question: Question) -> str:
    return hashlib.sha256("\n".join([facts, company, question.text, *question.options]).encode()).hexdigest()
