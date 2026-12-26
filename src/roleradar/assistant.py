"""Asks Claude about the form questions that no rule answers, and checks every answer against your facts.

Claude sees your resume without your name, email, phone number and links. It gets no tools.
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
MAX_ANSWER, MAX_DRAFT = 300, 1200
# Your promises, your health and your past with the law are for you to state. So is money.
_YOURS = re.compile(
    r"\b(?:agree|consent|certif\w+|acknowledge\w*|attest|declar\w+|terms|privacy|signature|criminal|convict\w*|felony|offen[cs]e"
    r"|health|medical|vaccin\w+|accommodation|disab\w+|government|procurement|independence|conflict of interest|non ?compete|salary|ctc|compensation"
    r"|citizen\w*|national(?:ity)?|resident|sanction\w*|export|immigration|lawsuit|litigation"
    r"|authori[sz]ed to work|right to work|visa|sponsor\w*|passport|aadhaar|pan (?:card|number)|date of birth|age)\b"
)
_ABOUT_SKILLS = re.compile(r"\b(?:experience\w*|worked|used|familiar|skills?|knowledge|proficien\w+)\b")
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
            try:
                proposed = self._reader.answer_form(facts, known.company, unseen[:MAX_QUESTIONS])
            except LLMError as error:
                self._report("think", str(error))
                return self._usable(found)
            for number, question in enumerate(unseen[:MAX_QUESTIONS], start=1):
                answer = next((a for a in proposed if a.number == number), FormAnswer(number=number))
                checked = check(answer, question, facts)
                self._memory.remember_thought(_key(facts, known.company, question), checked or FormAnswer(number=number))
                found[question.text] = checked or FormAnswer(number=number)
        return self._usable(found)

    def _usable(self, found: dict[str, FormAnswer]) -> dict[str, str]:
        usable = {text: answer for text, answer in found.items() if answer.answer and (self._drafts or not answer.draft)}
        for text, answer in usable.items():
            why = "A draft for you to check" if answer.draft else f'Your details say "{answer.quote}"'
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


def check(answer: FormAnswer, question: Question, facts: str) -> FormAnswer | None:
    """Keep an answer only if your facts back it. A draft may only use numbers that are in your facts."""
    text = (answer.answer or "").strip()
    if not text or len(text) > (MAX_DRAFT if answer.draft else MAX_ANSWER):
        return None
    if question.options:
        text = next((option for option in question.options if plain(option) == plain(text)), "")
        if not text or answer.draft:
            return None
        if plain(text).split()[0] == "no" and _ABOUT_SKILLS.search(plain(question.text)):
            return None  # That a resume does not mention something does not mean "No".
    elif numbers_in(text) - numbers_in(facts) or _years_claimed(text) - _years_claimed(facts):
        return None
    if answer.draft:
        return answer.model_copy(update={"answer": text}) if question.kind in ("text", "long") else None
    quote = plain(answer.quote)
    if len(quote) < 3 or f" {quote} " not in f" {plain(facts)} ":
        return None
    return answer.model_copy(update={"answer": text})


def _years_claimed(text: str) -> set[float]:
    """The numbers of years, so that "20 minutes" in a resume never backs "20 years"."""
    stated = re.findall(r"Total years of experience: (\d+)|(\d+(?:\.\d+)?|[a-z]+)\s*\+?\s*(?:years?|yrs?)\b", text, re.IGNORECASE)
    return {number for pair in stated for number in numbers_in(" ".join(pair))}


def _key(facts: str, company: str, question: Question) -> str:
    return hashlib.sha256("\n".join([facts, company, question.text, *question.options]).encode()).hexdigest()
