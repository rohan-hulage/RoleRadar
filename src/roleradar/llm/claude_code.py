"""Salary search with Claude Code, on your own Claude plan. No API key is needed.

It runs the official `claude` program that you installed and signed in to. Web search is the only tool it gets.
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
from roleradar.llm.claude import PAY_PROMPT, role_text
from roleradar.models import Match
from roleradar.pay import PayReport, Quote, read_report

PROMPT = f"""{PAY_PROMPT}

After the RANGE line, add these two lines:
QUOTE: <the words from the search results that state these amounts, copied exactly>
SOURCE: <the link of the result they come from>"""

TIMEOUT_SECONDS = 180
_OPTIONS = [
    "--tools", "WebSearch", "--allowedTools", "WebSearch", "--strict-mcp-config", "--safe-mode",
    "--no-session-persistence", "--max-turns", "8", "--model", "sonnet", "--output-format", "stream-json", "--verbose",
]  # fmt: skip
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
        return read_answer(self._run(role_text(job)), today)

    def _run(self, question: str) -> str:
        # Without the key it uses your plan, and cannot bill your API account by surprise.
        env = {name: value for name, value in os.environ.items() if name != "ANTHROPIC_API_KEY"}
        command = [self._program, "-p", question, "--system-prompt", PROMPT, *_OPTIONS]
        try:
            with tempfile.TemporaryDirectory() as empty:  # So that it sees none of your files.
                done = subprocess.run(
                    command, cwd=empty, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                    timeout=TIMEOUT_SECONDS,
                )  # fmt: skip
        except subprocess.TimeoutExpired as error:
            raise LLMError("Claude Code took too long to search. It will be tried again next time.") from error
        except OSError as error:
            raise LLMError("Claude Code could not be started. Install it again.") from error
        return done.stdout


def read_answer(output: str, today: date) -> PayReport:
    """Keep the amount only if its quote and link are really in the search results."""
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
                    "Claude Code could not search. Run claude in a terminal to see if you are signed in, or have"
                    " reached your plan's limit."
                )
            answer = event.get("result", "")
    if answer is None:
        raise LLMError("Claude Code gave no answer. Run claude in a terminal to check that it works.")
    quote, source = _QUOTE.search(answer), _SOURCE.search(answer)
    if not quote or not source or source[1] not in results or _plain(quote[1]) not in _plain(results):
        return PayReport(looked_on=today)
    site = source[1].split("/")[2].removeprefix("www.")
    said = _SOURCE.sub("", _QUOTE.sub("", answer))
    return read_report(said, [Quote(url=source[1], title=site, text=quote[1].strip(' "“”'))], today)


def _tool_results(content: object) -> str:
    """The text that the web search returned, given as text or as a list of text blocks."""
    texts = []
    for block in content if isinstance(content, list) else []:
        if block.get("type") == "tool_result":
            found = block.get("content")
            texts += [found] if isinstance(found, str) else [part.get("text", "") for part in found or []]
    return "\n".join(texts)


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[\w₹$€£.,%-]+", text.lower()))
