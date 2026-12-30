"""Salary search through the `claude` program. A small script stands in for it."""

import json
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import date

import pytest

from roleradar.llm import LLMError, make_pay_finder
from roleradar.llm.claude_code import ClaudeCode, read_answer
from roleradar.pay import PayReport, PayReports
from roleradar.workflow import look_up_pay
from tests.test_experience_and_pay import match

TODAY = date(2026, 12, 25)
LINK = "https://pay.example/acme"
FOUND = f'Links: [{{"title":"Acme pay","url":"{LINK}"}}] Staff Engineer at Acme earns ₹19 Lakhs - ₹22.5 Lakhs per year.'
ANSWER = f"""Staff Engineers at Acme in India, by Acme pay.
RANGE: INR 1900000-2250000 per year
QUOTE: ₹19 Lakhs - ₹22.5 Lakhs per year
SOURCE: {LINK}"""


def output(answer=ANSWER, found=FOUND, **result):
    """What Claude Code prints, one event on each line."""
    block = {"type": "tool_result", "tool_use_id": "1", "content": found}
    events = [
        {"type": "system", "subtype": "init"},
        {"type": "user", "message": {"role": "user", "content": [block]}},
        {"type": "result", "subtype": "success", "is_error": False, "result": answer} | result,
    ]
    return "\n".join(map(json.dumps, events))


@pytest.mark.parametrize("found", [FOUND, [{"type": "text", "text": FOUND}]])
def test_pay_is_kept_with_its_quote_and_link(found):
    report = read_answer(output(found=found), TODAY)
    assert (report.amount, report.about) == ("₹19–22.5 lakh a year", "Staff Engineers at Acme in India, by Acme pay.")
    assert (report.quotes[0].url, report.quotes[0].title) == (LINK, "pay.example")


@pytest.mark.parametrize(
    "answer",
    [
        "NOT FOUND",
        ANSWER.replace("SOURCE: https://pay.example/acme", "SOURCE: https://made-up.example/"),
        ANSWER.replace("QUOTE: ₹19 Lakhs - ₹22.5 Lakhs", "QUOTE: ₹19 Lakhs - ₹30 Lakhs"),  # Not in the results.
        ANSWER.replace("2250000", "3000000"),  # Not in the quote.
        ANSWER.split("QUOTE")[0],
    ],
)
def test_pay_that_the_search_does_not_support_is_dropped(answer):
    assert read_answer(output(answer), TODAY) == PayReport(looked_on=TODAY)


@pytest.mark.parametrize("printed", ["", "not json", output(is_error=True), output(subtype="error_max_turns")])
def test_a_failed_search_is_not_taken_for_no_salary(printed):
    with pytest.raises(LLMError, match="Run claude in a terminal"):
        read_answer(printed, TODAY)


@pytest.mark.skipif(sys.platform == "win32", reason="The stand-in program is a script, which Windows cannot run like this.")
def test_the_program_gets_only_the_role_and_only_web_search(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    program, seen = tmp_path / "claude", tmp_path / "seen.json"
    program.write_text(f"""#!{sys.executable}
import json, os, sys
json.dump([sys.argv, os.listdir(), "ANTHROPIC_API_KEY" in os.environ], open({str(seen)!r}, "w"))
print({output()!r})
""")
    program.chmod(0o755)
    report = ClaudeCode(str(program)).find_pay(match("1", place="Pune", experience="5–8 years"), TODAY)
    assert report.amount == "₹19–22.5 lakh a year"
    arguments, files, has_key = json.loads(seen.read_text())
    assert arguments[2].split("\n")[1:-1] == [
        "Company: Acme", "Role: Staff Engineer", "Place: Pune", "Experience asked for: 5–8 years"
    ]  # fmt: skip
    assert arguments[arguments.index("--tools") + 1] == "WebSearch"
    assert files == [] and not has_key  # A key would be billed to your API account.


def test_a_missing_program_is_reported():
    with pytest.raises(LLMError, match="Install it again"):
        ClaudeCode("/no/such/claude").find_pay(match("1"), TODAY)
    assert make_pay_finder() is None


def test_lookups_stop_at_the_first_failure_and_go_on_next_time():
    class Finder:
        asked = 0

        def find_pay(self, job, today):
            self.asked += 1
            raise LLMError("Your plan's limit is reached.")

    jobs, steps, finder = [match(str(i), company=f"Company {i}") for i in range(20)], [], Finder()
    with closing(sqlite3.connect(":memory:", check_same_thread=False)) as connection:
        reports = PayReports(connection)
        found = look_up_pay(jobs, reports, finder, TODAY, threading.Event(), lambda *step: steps.append(step))
        assert (found, len(steps), len(reports.missing(jobs, TODAY, 99))) == (0, 1, 20)
    assert finder.asked <= 3
