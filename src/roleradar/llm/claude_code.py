"""Salary search and form questions with Claude Code, on your own Claude plan. No API key is needed.

It runs the official `claude` program that you installed and signed in to. Web search is the only tool it ever gets, and only
for a salary or a public fact. When it is told about you, to answer the questions of a form, it gets no tool at all.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from roleradar.llm.base import LLMError
from roleradar.llm.claude import (
    FORM_PROMPT,
    LOOK_UP_PROMPT,
    PAY_PROMPT,
    form_text,
    look_up_text,
    only_words,
    read_notes,
    role_text,
)
from roleradar.models import FormAnswer, FormAnswers, Match, Question, WebNote
from roleradar.pay import PayReport, Quote, read_report

PROMPT = f"""{PAY_PROMPT}

After the RANGE line, add these two lines:
QUOTE: <the words from the search results that state these amounts, copied exactly>
SOURCE: <the link of the result they come from>"""

FORM_ANSWERS_PROMPT = f"""{FORM_PROMPT}

Answer with only this JSON, and nothing before or after it:
{{"answers": [{{"number": 1, "answer": "..." or null, "quote": "...", "draft": false}}]}}"""

TIMEOUT_SECONDS = 180
_OPTIONS = [
    "--strict-mcp-config", "--safe-mode", "--no-session-persistence", "--model", "sonnet",
    "--output-format", "stream-json", "--verbose",
]  # fmt: skip
_SEARCH = ["--tools", "WebSearch", "--allowedTools", "WebSearch", "--max-turns", "8"]
_NO_TOOLS = ["--tools", "", "--disallowedTools", "mcp__*", "--max-turns", "1"]
_QUOTE = re.compile(r"^\W*QUOTE:\s*(.+)$", re.MULTILINE)
_SOURCE = re.compile(r"^\W*SOURCE:\s*<?(https?://[^\s>]+)>?.*$", re.MULTILINE)


def find_claude_code() -> str | None:
    """Where the program is, if you installed it."""
    usual = Path.home() / ".local/bin/claude"
    return shutil.which("claude") or (str(usual) if usual.exists() else None)


class ClaudeCode:
    def __init__(self, program: str) -> None:
        self._program = program

    def find_pay(self, job: Match, today: date) -> PayReport:
        return read_answer(self._run(role_text(job), PROMPT, _SEARCH), today)

    def answer_form(self, facts: str, company: str, questions: list[Question]) -> list[FormAnswer]:
        return read_form_answers(self._run(form_text(facts, company, questions), FORM_ANSWERS_PROMPT, _NO_TOOLS))

    def look_up(self, company: str, questions: list[Question]) -> list[WebNote]:
        answer, results = _read_output(self._run(look_up_text(company, questions), LOOK_UP_PROMPT, _SEARCH))
        return read_notes(answer, lambda url, quote: url in results and only_words(quote) in only_words(results))

    def _run(self, question: str, prompt: str, tools: list[str]) -> str:
        # Without the key it uses your plan, and cannot bill your API account by surprise.
        env = {name: value for name, value in os.environ.items() if name != "ANTHROPIC_API_KEY"}
        command = [self._program, "-p", question, "--system-prompt", prompt, *tools, *_OPTIONS]
        try:
            with tempfile.TemporaryDirectory() as empty:  # So that it sees none of your files.
                done = subprocess.run(
                    command, cwd=empty, env=env, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                    timeout=TIMEOUT_SECONDS,
                )  # fmt: skip
        except subprocess.TimeoutExpired as error:
            raise LLMError("Claude Code took too long to answer. It will be tried again next time.") from error
        except OSError as error:
            raise LLMError("Claude Code could not be started. Install it again.") from error
        return done.stdout


def read_answer(output: str, today: date) -> PayReport:
    """Keep the amount only if its quote and link are really in the search results."""
    answer, results = _read_output(output)
    quote, source = _QUOTE.search(answer), _SOURCE.search(answer)
    if not quote or not source or source[1] not in results or only_words(quote[1]) not in only_words(results):
        return PayReport(looked_on=today)
    site = source[1].split("/")[2].removeprefix("www.")
    said = _SOURCE.sub("", _QUOTE.sub("", answer))
    return read_report(said, [Quote(url=source[1], title=site, text=quote[1].strip(' "“”'))], today)


def read_form_answers(output: str) -> list[FormAnswer]:
    answer, _ = _read_output(output)
    try:
        return FormAnswers.model_validate_json(answer[answer.index("{") : answer.rindex("}") + 1]).answers
    except ValueError as error:  # No JSON, or not in the form asked for.
        raise LLMError("Claude's answers could not be read. They will be asked for again next time.") from error


def _read_output(output: str) -> tuple[str, str]:
    """The final answer, and the text that web searches returned."""
    answer, results = None, ""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "user":
            results += _tool_results(event.get("message", {}).get("content"))
        elif event.get("type") == "result":
            if event.get("is_error") or event.get("subtype") != "success":
                raise LLMError(
                    "Claude Code could not answer. Run claude in a terminal to see if you are signed in, or have"
                    " reached your plan's limit."
                )
            answer = event.get("result", "")
    if answer is None:
        raise LLMError("Claude Code gave no answer. Run claude in a terminal to check that it works.")
    return answer, results


def _tool_results(content: object) -> str:
    """The text that the web search returned, given as text or as a list of text blocks."""
    texts = []
    for block in content if isinstance(content, list) else []:
        if block.get("type") == "tool_result":
            found = block.get("content")
            texts += [found] if isinstance(found, str) else [part.get("text", "") for part in found or []]
    return "\n".join(texts)
