"""What RoleRadar needs from an LLM. It extracts facts. It never scores."""

from datetime import date
from typing import Protocol

from roleradar.models import FormAnswer, JobDetails, Match, Question
from roleradar.pay import PayReport


class LLMError(Exception):
    """The LLM could not give a usable answer. The message is safe to show the user."""


class LLM(Protocol):
    name: str

    def extract_job(self, job_text: str) -> JobDetails: ...


class PayFinder(Protocol):
    def find_pay(self, job: Match, today: date) -> PayReport:
        """Search the web for what this role pays at this company."""
        ...


class FormReader(Protocol):
    def answer_form(self, facts: str, company: str, questions: list[Question]) -> list[FormAnswer]:
        """Propose answers to the questions of an application form, from these facts only."""
        ...
