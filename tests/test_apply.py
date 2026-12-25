"""The form-filling agent, against made-up forms on this computer. Nothing is sent anywhere."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from roleradar import apply as agent
from roleradar.applicant import answer, details_from
from roleradar.apply import ApplyError, apply_alone, form_address, open_for_you
from roleradar.resume import load_resume
from tests.conftest import ROOT

RESUME = ROOT / "samples/resumes/maya_backend.docx"
FORM = """<!doctype html><title>Apply</title><h1>Python Developer</h1><p>Thank you for applying early.</p>
<form onsubmit="event.preventDefault(); window.sent = Object.fromEntries(new FormData(this));
  document.title = JSON.stringify(Object.keys(sent)); this.outerHTML = '<p>Your application has been submitted</p>'">
<label>Full name * <input name="name" required></label>
<label>Email * <input type="email" name="email" required></label>
<div style="display:none"><label>Leave empty <input name="trap"></label></div>
<label>Resume/CV * <input type="file" name="resume" required></label>
EXTRA
<button type="button">Cancel</button><button>Submit application</button></form>"""
CITY = """<div><label for="c">Location (City)*</label><input id="c" role="combobox" aria-required="true"
 oninput="l.innerHTML = this.value ? '<div role=option>Bengaluru Rural</div><div role=option>Bengaluru, India</div>' : ''">
 <div id="l" onclick="c.value = event.target.innerText; this.innerHTML = ''"></div></div>"""
NOTICE = """<div class="q"><div>Notice period?<span> *</span></div>
<label><input type="radio" name="n" value="1" required>30 days</label><label><input type="radio" name="n" value="2">60 days</label></div>"""


@pytest.fixture
def apply(tmp_path, monkeypatch):
    """Serve one form, and run the agent on it."""
    monkeypatch.setattr(agent, "READ_RESUME_SECONDS", 0.1)
    monkeypatch.setattr(agent, "LOOK_FOR_FORM_SECONDS", 1)
    monkeypatch.setattr(agent, "LOOK_FOR_BOT_CHECK_SECONDS", 1)
    monkeypatch.setattr(agent, "WAIT_AFTER_SUBMIT_SECONDS", 1.5)
    handler = partial(SimpleHTTPRequestHandler, directory=tmp_path)
    handler.func.log_message = lambda *_: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    details, steps = details_from(load_resume(RESUME)), []

    def run(extra="", saved=None, page=None, for_you=False):
        steps.clear()
        (tmp_path / "form.html").write_text(page or FORM.replace("EXTRA", extra), encoding="utf-8")
        address = f"http://127.0.0.1:{server.server_port}/form.html"
        try:
            shared = address, lambda q: answer(q, saved or {}, details), RESUME, lambda *step: steps.append(step)
            if for_you:
                return open_for_you(*shared, threading.Event(), hidden=True, wait_seconds=1.5)
            return apply_alone(*shared, lambda: steps.append(("before submit", "")))
        except ApplyError as error:
            if "Google Chrome could not" in str(error):
                pytest.skip("Google Chrome is not installed")
            raise

    run.steps = steps
    yield run
    server.shutdown()


def test_a_simple_form_is_filled_in_and_sent(apply):
    outcome = apply(CITY)
    assert [step for step, _ in apply.steps] == ["open form", "fill in form", "before submit", "submit"]
    assert outcome.submitted and outcome.questions == []
    assert outcome.filled == {"Resume": RESUME.name, "Full name": "Maya Fernandes", "Email": "maya@example.com",
                              "Location (City)": "Bengaluru"}  # fmt: skip


def test_a_form_opened_for_you_is_filled_in_and_left_to_you(apply):
    outcome = apply(NOTICE, for_you=True)
    assert not outcome.submitted and "Full name" in outcome.filled and outcome.questions == ["Notice period?"]
    assert apply.steps[-1] == ("wait for you", "In the Chrome window, answer what is left (1), then press Submit.")


def test_a_site_that_confirms_nothing_is_reported_as_unsure(apply):
    page = FORM.replace("EXTRA", "").replace("Your application has been submitted", "Something went wrong")
    outcome = apply(page=page)
    assert (outcome.submitted, outcome.pressed_submit) == (False, True)


def test_an_unknown_question_is_left_for_you_then_answered_from_your_saved_answer(apply):
    outcome = apply(NOTICE)
    assert (outcome.submitted, outcome.questions) == (False, ["Notice period?"])
    assert outcome.filled == {} and [step for step, _ in apply.steps] == ["open form"]  # Your resume was not uploaded.
    assert apply(NOTICE, saved={"notice period": "60 days"}).submitted
    assert apply(NOTICE, saved={"notice period": "2 weeks"}).questions == ["Notice period?"]  # Not offered.


def test_yes_no_buttons_with_a_drawn_star_are_understood(apply):
    question = """<style>.r::after { content: '*' }</style><div><label class="r">Can you work in India?</label><div>
      <button type="button" onclick="v.checked = true">Yes</button><button type="button">No</button>
      <input type="checkbox" id="v" name="work" style="display:none"></div></div>"""
    assert apply(question).questions == ["Can you work in India?"]
    assert apply(question, saved={"Can you work in India?": "Yes"}).submitted


def test_a_question_that_appears_later_stops_the_agent(apply):
    more = """<div id="more"></div><script>document.querySelector("[name=email]").oninput = () => {
      more.innerHTML = "<label>Why do you want this job? * <input required></label>" }</script>"""
    outcome = apply(more)
    assert (outcome.submitted, outcome.questions) == (False, ["Why do you want this job?"])


def test_a_list_is_named_by_its_question_and_not_by_its_first_option(apply):
    question = """<div><div>Notice period?<span> *</span></div><select name="n" required>
      <option value="">Select...</option><option>30 days</option></select></div>"""
    assert apply(question).questions == ["Notice period?"]
    assert apply(question, saved={"Notice period?": "30 days"}).submitted


def test_a_required_tick_box_is_never_ticked_for_you(apply):
    outcome = apply('<label><input type="checkbox" name="ok" required> I agree to the terms *</label>')
    assert (outcome.submitted, outcome.questions) == (False, ["I agree to the terms"])


LATE = """<script>setTimeout(() => { const s = document.createElement("script"); s.src = "/recaptcha/enterprise.js";
document.body.append(s) }, 600)</script>"""


@pytest.mark.parametrize(
    "check", ['<div class="h-captcha"></div>', '<iframe src="/recaptcha/api2/anchor"></iframe>', LATE]
)
def test_a_form_with_a_bot_check_is_left_untouched(apply, check):
    outcome = apply(check)
    assert (outcome.submitted, outcome.has_bot_check, outcome.filled) == (False, True, {})
    assert [step for step, _ in apply.steps] == ["open form"]


@pytest.mark.parametrize(
    ("page", "message"),
    [
        ('<form><input name="user"><input type="password" name="p"></form>', "needs an account"),
        ("<p>This job is closed.</p>", "no application form"),
    ],
)
def test_pages_without_an_open_form_are_explained(apply, page, message):
    with pytest.raises(ApplyError, match=message):
        apply(page=page)


# ---------- Answers and addresses ----------


def test_contact_details_come_from_the_resume():
    details = details_from(load_resume(RESUME))
    assert details == {"Full name": "Maya Fernandes", "First name": "Maya", "Last name": "Fernandes",
                       "Email": "maya@example.com", "City": "Bengaluru", "Country": "India",
                       "Total years of experience": "8"}  # fmt: skip


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("E-mail address *", "maya@example.com"), ("Name", "Maya Fernandes"), ("Company name", None),
        ("Phone", None), ("Do you live in the city?", None), ("Country", "India"), ("notice   PERIOD", "30 days"),
        ("Why this company?", None), ("Name of your manager", None), ("Preferred First Name", "Maya"),
        ("What is your total years of work experience?", "8"), ("How many years of Java experience do you have?", None),
        ("Current CTC (In Lakhs - INR)", None),
    ],
)  # fmt: skip
def test_only_known_questions_are_answered(question, expected):
    assert answer(question, {"Notice period?": "30 days"}, details_from(load_resume(RESUME))) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://jobs.lever.co/acme/1", "https://jobs.lever.co/acme/1/apply"),
        ("https://jobs.ashbyhq.com/acme/1", "https://jobs.ashbyhq.com/acme/1/application"),
        ("https://job-boards.greenhouse.io/acme/jobs/1", "https://job-boards.greenhouse.io/acme/jobs/1"),
        ("https://acme.example/jobs?gh_jid=7", "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=7"),
        ("https://acme.example/careers/8564138", "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=8564138"),
        ("https://www.linkedin.com/jobs/view/1", None), ("https://jobs.lever.co.evil.example/1", None),
        ("https://evilgreenhouse.io/1", None), ("http://jobs.lever.co/acme/1", None), (None, None),
    ],
)  # fmt: skip
def test_the_agent_only_applies_on_known_company_boards(url, expected):
    assert form_address(url, {"Acme": "acme"}, "Acme") == expected
