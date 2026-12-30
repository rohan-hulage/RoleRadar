"""The form-filling agent, against made-up forms on this computer. Nothing is sent anywhere."""

import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from roleradar import apply as agent
from roleradar.applicant import Answers, Known, details_from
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
    monkeypatch.setattr(agent, "KEEP_SECONDS", 0.1)
    monkeypatch.setattr(agent, "LOOK_FOR_FORM_SECONDS", 1)
    monkeypatch.setattr(agent, "LOOK_FOR_BOT_CHECK_SECONDS", 1)
    monkeypatch.setattr(agent, "WAIT_AFTER_SUBMIT_SECONDS", 1.5)
    monkeypatch.setattr(agent, "ATTACH_WAITS", (0, 0.2, 0.2))
    monkeypatch.setattr(agent, "SEE_RESUME_SECONDS", 1)
    monkeypatch.setattr(agent, "SEARCH_LIST_SECONDS", 1)
    handler = partial(SimpleHTTPRequestHandler, directory=tmp_path)
    handler.func.log_message = lambda *_: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    resume, steps, saved_typing = load_resume(RESUME), [], []

    def run(extra="", saved=None, page=None, for_you=False, think=None, wait=1.5, typed=None):
        steps.clear()
        saved_typing.clear()
        (tmp_path / "form.html").write_text(page or FORM.replace("EXTRA", extra), encoding="utf-8")
        address = f"http://127.0.0.1:{server.server_port}/form.html"
        try:
            job = {"title": "Python Developer", "matched": ["Python", "AWS"]}
            answers = Answers(Known(resume=resume, saved=saved or {}, company="Acme", **job), think, drafts=for_you)
            shared = address, answers, RESUME, lambda *step: steps.append(step)
            if for_you:
                keep = lambda typed, left: saved_typing.append((dict(typed), left.questions))  # noqa: E731
                return open_for_you(*shared, threading.Event(), typed, keep, hidden=True, wait_seconds=wait)
            return apply_alone(*shared, lambda: steps.append(("before submit", "")))
        except ApplyError as error:
            if "Google Chrome could not" in str(error):
                pytest.skip("Google Chrome is not installed")
            raise

    run.steps, run.kept = steps, saved_typing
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
    assert apply.steps[-1][1] == (
        "In the Chrome window, answer what is left (1, in orange), check the answers, then press Submit. "
        "What you type is saved, so you can also go on later."
    )
    assert outcome.options == {"Notice period?": ["30 days", "60 days"]}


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
    outcome = apply(check + NOTICE)
    assert (outcome.submitted, outcome.has_bot_check, outcome.filled) == (False, True, {})
    assert [step for step, _ in apply.steps] == ["open form"]
    assert outcome.questions == ["Notice period?"]  # So that you can answer it before you open the form.


# ---------- Attaching the resume ----------

# As on Greenhouse: the real box is hidden, and a script that starts late shows the file it was given.
UPLOAD = """<div role="group" aria-labelledby="r"><div id="r">Resume/CV *</div><button type="button">Attach</button>
<label style="position:absolute;opacity:0" for="resume">Attach</label>
<input type="file" id="resume" style="position:absolute;opacity:0;width:1px"><p id="shown"></p></div>
<script>setTimeout(() => { resume.onchange = () => { shown.innerText = SHOWN } }, DELAY)</script>"""
PLAIN_UPLOAD = '<label>Resume/CV * <input type="file" name="resume" required></label>'


def upload_page(shown="resume.files[0].name.toUpperCase()", delay=1300):
    return FORM.replace("EXTRA", "").replace(PLAIN_UPLOAD, UPLOAD.replace("SHOWN", shown).replace("DELAY", str(delay)))


def test_the_resume_is_attached_again_if_the_page_dropped_it(apply):
    outcome = apply(page=upload_page())
    assert outcome.submitted and outcome.filled["Resume"] == RESUME.name


def test_a_resume_that_the_page_does_not_show_is_never_called_attached(apply):
    page = upload_page(shown="'Upload failed'")
    outcome = apply(page=page)
    assert (outcome.submitted, outcome.filled) == (False, {}) and "attach it yourself" in outcome.note
    outcome = apply(page=page, for_you=True)
    assert "attach it yourself" in dict(apply.steps)["attach resume"]
    assert outcome.filled == {"Full name": "Maya Fernandes", "Email": "maya@example.com"}  # The rest is still done.
    assert outcome.questions == ["Resume/CV"]


# ---------- Understanding questions ----------


def test_questions_in_other_words_are_answered_from_your_details(apply):
    more = """<label>In what city and state is your primary residence? (e.g. San Jose, CA) * <input name="a" required></label>
      <label>Current Title * <input name="b" required></label>
      <div><div>Have you previously worked for Acme? *</div><select name="c" required><option value="">Select...</option>
      <option>Yes, I have worked for Acme</option><option>No, I have never worked for Acme</option></select></div>"""
    outcome = apply(more)
    assert outcome.submitted and list(outcome.filled.values())[3:] == [
        "Bengaluru, Karnataka", "Senior Software Engineer", "No, I have never worked for Acme"
    ]  # fmt: skip


def test_claude_is_asked_only_about_what_no_rule_answers(apply):
    asked = []

    def think(questions):
        asked.extend(q.text for q in questions)
        return {"Which payment systems have you built?": "Payment APIs"}

    extra = NOTICE + '<label>Which payment systems have you built? * <input name="p" required></label>'
    outcome = apply(extra, think=think)
    assert asked == ["Notice period?", "Which payment systems have you built?"]
    assert (outcome.submitted, outcome.questions) == (False, ["Notice period?"])


def test_a_box_that_asks_you_to_agree_says_to_what(apply):
    box = """<fieldset><legend>Privacy Policy *</legend>
      <label><input type="checkbox" name="ok" required>I Agree</label></fieldset>"""
    assert apply(box).questions == ["Privacy Policy: I Agree"]
    assert apply(box, saved={"Agree to the privacy policy and terms that a form requires": "Yes"}).submitted


def test_a_list_drawn_by_a_script_is_read_and_its_choice_recognised(apply):
    drawn = """<div><label for="s">Do you need a visa to work here?*</label><div class="shell"><div id="v"></div>
      <input id="s" role="combobox" aria-required="true" onclick="l.innerHTML = '<div role=option>Yes</div><div role=option>No</div>'"
       onkeydown="l.innerHTML = ''"><div id="l" onclick="v.className = 'x__single-value'; v.innerText = event.target.innerText;
       this.innerHTML = ''"></div></div></div>"""
    outcome = apply(drawn)
    assert (outcome.questions, outcome.options) == (["Do you need a visa to work here?"], {"Do you need a visa to work here?": ["Yes", "No"]})
    assert apply(drawn, saved={"Do you need a visa to work here?": "No"}).submitted


def test_dates_say_what_they_are_of_and_a_school_is_searched_by_typing(apply):
    lists = """<div class="shell"><label for="school">School *</label><input id="school" role="combobox" aria-required="true"
      oninput="s.innerHTML = this.value ? '<div role=option>Hillview College</div><div role=option>Hillview Institute</div>' : ''">
      <div id="s" onclick="school.value = event.target.innerText; this.innerHTML = ''"></div></div>"""
    years = '<label>Start date year * <input name="{0}1" required></label><label>End date year * <input name="{0}2" required></label>'
    outcome = apply(lists + years.format("e") + '<label>Company name <input name="c"></label>' + years.format("j"))
    assert outcome.questions == ["Job: Start date year", "Job: End date year"]
    outcome = apply(lists + years.format("e"))
    assert outcome.submitted and list(outcome.filled.values())[3:] == ["2014", "2018", "Hillview Institute"]  # Lists come last.


def test_a_list_without_the_college_is_searched_for_the_university(apply):
    lists = """<div class="shell"><label for="school">School *</label><input id="school" role="combobox" aria-required="true"
      oninput="s.innerHTML = 'university of bombay'.startsWith(this.value.toLowerCase()) && this.value
        ? '<div role=option>University of Bombay</div>' : ''">
      <div id="s" onclick="school.value = event.target.innerText; this.innerHTML = ''"></div></div>"""
    assert apply(lists).questions == ["School"]
    outcome = apply(lists, saved={"University": "University of Mumbai"})
    assert outcome.submitted and outcome.filled["School"] == "University of Bombay"


def test_what_you_type_yourself_is_kept_for_the_next_form(apply):
    # Some time after the agent has typed the email, "you" choose an answer and send the form.
    typed = NOTICE + """<script>document.querySelector("[name=email]").oninput = () => setTimeout(() => {
      document.querySelector("[name=n][value='2']").click();
      setTimeout(() => document.querySelector("form").requestSubmit(), 900) }, 2500)</script>"""
    outcome = apply(typed, for_you=True, wait=6)
    assert (outcome.submitted, outcome.learned) == (True, {"Notice period?": "60 days"})


MORE = """<label>Why Acme? * <textarea name="why" required></textarea></label>
<label>Security code * <input name="code" required></label>
<label><input type="checkbox" name="ok" required> I agree to the terms *</label>"""
YOU_TYPE = """<script>document.querySelector("[name=email]").oninput = () => setTimeout(() => {
  document.querySelector("[name=n][value='2']").click(); document.querySelector("[name=why]").value = "I like maps.";
  document.querySelector("[name=code]").value = "123456"; document.querySelector("[name=ok]").click() }, 2500)</script>"""


@pytest.mark.parametrize("you_close", [None, "the window", "Chrome"])
def test_what_you_type_is_saved_as_you_go_and_filled_in_again(apply, monkeypatch, you_close):
    wait_for_confirmation, closed = agent._wait_for_confirmation, []

    def wait(page, already_said, stop, seconds, watch):
        def then_close():
            if (changed := watch()) and you_close:
                (page if you_close == "the window" else page.context.browser).close()
                closed.append(you_close)
            return changed

        return wait_for_confirmation(page, already_said, stop, 60 if you_close else seconds, then_close)

    monkeypatch.setattr(agent, "_wait_for_confirmation", wait)
    outcome = apply(NOTICE + MORE + YOU_TYPE, for_you=True, wait=4)
    monkeypatch.setattr(agent, "_wait_for_confirmation", wait_for_confirmation)
    assert closed == ([you_close] if you_close else [])
    assert not outcome.submitted and outcome.learned == {} and outcome.questions == []
    assert apply.kept[0] == ({}, ["Notice period?", "Security code", "I agree to the terms"])  # "Why Acme?" has a draft, until you type your own.
    typed, left = apply.kept[-1]
    # A code works once, and agreeing is for you to do again.
    assert (sorted(typed.values()), left) == (["60 days", "I like maps."], [])

    outcome = apply(NOTICE + MORE, for_you=True, typed=typed)
    assert outcome.questions == ["Security code", "I agree to the terms"]
    assert (outcome.filled["Notice period?"], outcome.filled["Why Acme?"]) == ("60 days", "I like maps.")
    assert apply.kept[-1][0] == typed  # Still there for the next time.


def test_answers_to_questions_with_the_same_or_no_name_return_to_their_own_place(apply):
    twice = '<label>Year <input name="y"></label>' * 2
    unnamed = '<div><label><input type="radio" name="u" value="1"><span></span></label><label><input type="radio" name="u" value="2"><span></span></label></div>'
    type_it = """<script>document.querySelector("[name=email]").oninput = () => setTimeout(() => {
      const [one, two] = document.querySelectorAll("[name=y]"); one.value = "2015"; two.value = "2019";
      document.querySelector("[name=u][value='2']").click() }, 2500)</script>"""
    apply(twice + unnamed + type_it, for_you=True, wait=4)
    typed, _ = apply.kept[-1]
    assert sorted(typed.values()) == ["2", "2015", "2019"]
    show = "<script>setInterval(() => document.title = JSON.stringify([...new FormData(document.forms[0]).entries()]), 100)</script>"
    seen, wait = [], agent._wait_for_confirmation
    agent._wait_for_confirmation = lambda page, *rest: page.wait_for_timeout(300) or seen.append(page.title()) or False
    try:
        apply(twice + unnamed + show, for_you=True, typed=typed)
    finally:
        agent._wait_for_confirmation = wait
    assert [value for name, value in json.loads(seen[0]) if name in "yu"] == ["2015", "2019", "2"]


def test_the_window_stays_open_while_you_work_on_it(monkeypatch):
    monkeypatch.setattr(agent, "_confirmations", lambda _page: 0)
    clock = [0.0]
    monkeypatch.setattr(agent, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    wait = lambda ms: clock.append(clock.pop() + ms / 1000)  # noqa: E731
    page = SimpleNamespace(url="http://x/form", is_closed=lambda: False, wait_for_timeout=wait)
    changes = iter([True] * 10)
    assert not agent._wait_for_confirmation(page, 0, threading.Event(), 2, lambda: next(changes, False))
    assert clock[0] == 9 * 0.5 + 2  # Until the tenth change, and then the time without any.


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


READS_RESUME = """<script>
document.querySelector('[name=resume]').onchange = () => {
  document.querySelector('[name=name]').value = "maya fernandes"; document.querySelector('[name=email]').value = "wrong@example.org";
  for (const [name, value] of Object.entries(EXTRA_FIELDS)) document.querySelector(`[name=${name}]`).value = value;
};</script>"""


def reads(**fields):
    """A form that fills itself in from the resume, not always correctly."""
    return READS_RESUME.replace("EXTRA_FIELDS", json.dumps(fields))


def test_what_the_site_reads_from_the_resume_is_checked_and_corrected(apply):
    asks = '<label>Current company <input name="company"></label><label>City <input name="city"></label><label>Hobby <input name="hobby"></label>'
    outcome = apply(asks + reads(company="Lanternfish Payments", city="Bengaluru, India", hobby="Chess"), for_you=True)
    checked = dict(apply.steps)["check form"]
    assert "filled in 5 fields" in checked
    assert "Corrected: Email." in checked  # The name, company and city were right.
    assert "Not in your resume, so check: Hobby." in checked
    assert outcome.filled["Email"] == "maya@example.com" and outcome.filled["City"] == "Bengaluru, India"


def test_an_application_with_something_doubtful_from_the_site_is_not_sent(apply):
    outcome = apply('<label>Hobby <input name="hobby"></label>' + reads(hobby="Chess"))
    assert not outcome.pressed_submit
    assert outcome.questions == ["Hobby"]


def test_a_required_field_that_the_site_fills_in_from_the_resume_needs_no_answer(apply):
    # "Seniority" is no detail the agent knows, but the resume has the words.
    outcome = apply('<label>Seniority * <input name="level" required></label>' + reads(level="Senior Software Engineer"))
    assert outcome.submitted


def test_the_resume_is_not_uploaded_if_a_choice_is_left_to_you(apply):
    asks = '<label>Seniority * <input name="level" required></label>'
    outcome = apply(asks + '<label><input type="checkbox" name="terms" required> I agree to the terms *</label>' + reads(level="Senior Software Engineer"))
    assert "I agree to the terms" in outcome.questions
    assert not outcome.pressed_submit and "attach resume" not in dict(apply.steps) and outcome.filled == {}


def test_a_box_to_autofill_the_form_is_used_first(apply):
    box = """<div><p>Autofill from resume</p><label>Upload your resume here to autofill the form <input type="file" name="auto"></label></div>"""
    script = """<script>document.querySelector('[name=auto]').onchange = (e) => {
      document.querySelector('[name=level]').value = "Senior Software Engineer"; window.auto = e.target.files[0].name; };</script>"""
    outcome = apply(box + '<label>Seniority * <input name="level" required></label>' + script)
    assert outcome.submitted and outcome.filled["Resume"] == RESUME.name


def test_a_text_about_this_job_is_written_only_for_a_form_you_check(apply):
    why = '<label>Why do you want to join Acme? * <textarea name="why" required></textarea></label>'
    assert apply(why).questions == ["Why do you want to join Acme?"]
    outcome = apply(why, for_you=True)
    assert outcome.questions == []
    assert "Python and AWS" in outcome.filled["Why do you want to join Acme?"]


def test_the_window_shows_what_is_left_and_what_to_check(apply, monkeypatch):
    seen = {}

    def look(page, *_):
        seen["note"] = page.locator("#agent-note").inner_text()
        seen["marked"] = page.evaluate("[...document.querySelectorAll('[data-agent-mark]')].map(e => [e.name || e.className, e.style.outlineColor])")
        return False

    monkeypatch.setattr(agent, "_wait_for_confirmation", look)
    asks = '<label>Shoe size * <input name="shoes" required></label><label>Why do you want to join Acme? <textarea name="why"></textarea></label>'
    apply(asks + NOTICE, for_you=True)
    assert seen["note"].startswith("The agent filled in 4 fields.")
    assert "2 left to answer, in orange" in seen["note"] and "1 to check, in blue" in seen["note"]
    assert seen["marked"] == [["shoes", "rgb(249, 115, 22)"], ["why", "rgb(59, 130, 246)"], ["q", "rgb(249, 115, 22)"]]


def test_details_come_from_the_resume():
    details = details_from(load_resume(RESUME))
    assert details == {"Full name": "Maya Fernandes", "First name": "Maya", "Last name": "Fernandes",
                       "Email": "maya@example.com", "City": "Bengaluru", "Country": "India", "State": "Karnataka",
                       "City and state": "Bengaluru, Karnataka", "Current title": "Senior Software Engineer",
                       "Current company": "Lanternfish Payments", "Total years of experience": "8",
                       "Highest education": "Bachelor's degree", "Degree": "B.Tech", "Field of study": "Computer Science",
                       "School": "Hillview Institute", "Education start year": "2014", "Education end year": "2018",
                       "Skills": "Python, FastAPI, PostgreSQL, Docker, AWS, CI/CD, GitHub Actions, REST APIs, Django, pytest, Redis, Git, Linux"}  # fmt: skip


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://jobs.lever.co/acme/1", "https://jobs.lever.co/acme/1/apply"),
        ("https://jobs.ashbyhq.com/acme/1", "https://jobs.ashbyhq.com/acme/1/application"),
        ("https://job-boards.greenhouse.io/acme/jobs/1", "https://job-boards.greenhouse.io/acme/jobs/1"),
        ("https://acme.example/jobs?gh_jid=7", "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=7"),
        ("https://acme.example/careers/8564138", "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=8564138"),
        ("https://www.linkedin.com/jobs/view/1234567890", None), ("https://jobs.lever.co.evil.example/1", None),
        ("https://evilgreenhouse.io/1", None), ("http://jobs.lever.co/acme/1", None), (None, None),
        ("https://acme.keka.com/careers/jobdetails/12", "https://acme.keka.com/careers/applyjob/12"),
        ("https://acme.keka.com/login", None), ("https://acmekeka.com/careers/jobdetails/12", None),
        ("https://acme.zohorecruit.in/jobs/Careers/12/Engineer?source=RSS", "https://acme.zohorecruit.in/jobs/Careers/12/Engineer"),
        ("https://acme.teamtailor.com/jobs/12-engineer", "https://acme.teamtailor.com/jobs/12-engineer/applications/new"),
        ("https://careers.acme.example/jobs/12-engineer", None),
    ],
)  # fmt: skip
def test_the_agent_only_applies_on_known_company_boards(url, expected):
    source = "LinkedIn" if url and "linkedin" in url else "Greenhouse"
    assert form_address(url, {"Acme": "acme"}, "Acme", source) == expected


def test_a_company_can_show_its_teamtailor_jobs_under_its_own_name():
    form = "https://careers.acme.example/jobs/12-engineer/applications/new"
    assert form_address("https://careers.acme.example/jobs/12-engineer", {}, "Acme", "Teamtailor") == form


DRAWN = """<div><div>Rating STAR</div><div id="r" role="combobox" tabindex="0" onclick="o.hidden = false">-None-</div>
<div id="o" hidden onclick="r.innerText = event.target.innerText; this.hidden = true"><div role="option">-None-</div><div role="option">4</div>
<div role="option">5</div></div></div>"""


def test_a_drawn_list_without_a_text_box_is_seen_and_used(apply):
    outcome = apply(DRAWN.replace("STAR", "*"))
    assert outcome.questions == ["Rating"] and outcome.options == {"Rating": ["4", "5"]} and not outcome.pressed_submit
    outcome = apply(DRAWN.replace("STAR", "*"), saved={"Rating": "4"})
    assert outcome.submitted and outcome.filled["Rating"] == "4"
    assert apply(DRAWN.replace("STAR", "")).submitted  # Not required.


SYMBOLS = """<div><div>Expected salary *</div><div><span>&#8377;</span><br><input name="pay" required></div></div>
<div><div>Mobile *</div><div><div role="combobox" tabindex="0">(+91)</div><input name="mobile" required></div></div>
<div><label for="y">Experience (in years) *</label><input id="y" name="years" required><input value="Years" readonly></div>
<label>City* Required<input name="town" required></label>"""


def test_a_field_is_named_by_its_question_and_not_by_a_symbol_or_unit(apply):
    outcome = apply(SYMBOLS, saved={"Expected salary": "24 LPA"})
    assert outcome.questions == ["Mobile"]
    outcome = apply(SYMBOLS, saved={"Expected salary": "24 LPA", "Phone": "+91 98765 43210"})
    assert outcome.submitted
    assert outcome.filled == {
        "Full name": "Maya Fernandes", "Email": "maya@example.com", "Resume": RESUME.name, "Expected salary (₹)": "2400000",
        "Mobile": "+91 98765 43210", "Experience (in years)": "8", "City": "Bengaluru",
    }  # fmt: skip


CODES = "".join(f"<option>+{number}</option>" for number in range(85, 99))
PHONE = f"""<div><div>Phone *</div><div><select name="code" class="select2-hidden-accessible" tabindex="-1" aria-hidden="true">
<option></option>{CODES}</select><input name="phone" placeholder="Phone" required></div></div>"""


def test_the_country_code_beside_a_phone_number_is_chosen(apply):
    outcome = apply(PHONE)
    assert set(outcome.questions) == {"Country code", "Phone"}
    outcome = apply(PHONE, saved={"Phone": "+91 98765 43210"})
    assert outcome.submitted and outcome.filled["Country code"] == "+91"


def test_a_form_behind_a_button_is_opened(apply, monkeypatch):
    monkeypatch.setattr(agent, "LOOK_FOR_FORM_SECONDS", 3)
    before, form = FORM.replace("EXTRA", "").split("<form ")
    button = """<button onclick="this.replaceWith(t.content)">I'm interested</button><template id="t"><form """
    assert apply(page=f"{before}{button}{form}</template>").submitted


def test_a_notice_about_cookies_is_declined_and_never_accepted(apply):
    notice = """<div id="n" style="position:fixed;inset:0;background:#fff"><button type="button" onclick="window.said = 'yes'; n.remove()">Accept all cookies</button>
    <button type="button" onclick="n.remove()">Decline all non-necessary cookies</button></div>"""
    outcome = apply(page=FORM.replace("EXTRA", "").replace("<form ", notice + "<form ").replace("onsubmit=\"", "onsubmit=\"if (window.said) return false; "))
    assert outcome.submitted


def test_what_a_slow_site_drops_after_reading_the_resume_is_filled_in_again(apply):
    slow = """<label>City <input name="town"></label><script>document.querySelector('[name=town]').addEventListener("input", () => setTimeout(() => {
      document.querySelector('[name=town]').value = ''; document.querySelector('[name=name]').value = ''; }, 50), {once: true});</script>"""
    outcome = apply(slow, for_you=True)
    assert outcome.filled["City"] == "Bengaluru" and "Full name" in outcome.filled and outcome.questions == []


def test_only_what_the_page_keeps_is_reported_as_filled_in(apply):
    stubborn = '<label>City <input name="town" oninput="this.value = \'\'"></label>'
    assert "City" not in apply(stubborn, for_you=True).filled


def test_the_agent_waits_for_a_site_that_promises_to_fill_in_the_form(apply):
    late = """<p id="promise">Upload your resume to auto-fill the fields</p><label>Seniority * <input name="level" required></label>
    <script>document.querySelector('[name=resume]').onchange = () => { promise.remove(); setTimeout(() => {
      document.querySelector('[name=level]').value = "Senior Software Engineer"; }, 1200); };</script>"""
    assert apply(late).submitted


def test_a_file_name_shown_in_a_box_counts_as_attached(apply):
    shows = """<input id="shown" readonly><script>document.querySelector('[name=resume]').onchange = (e) => {
      shown.value = e.target.files[0].name; e.target.style.display = 'none'; };</script>"""
    assert apply(shows).filled["Resume"] == RESUME.name


def test_a_box_that_adds_one_skill_at_a_time_is_left_to_the_site(apply):
    assert "Skills" not in apply('<label>Skills <input name="skills" placeholder="Search and add skills"></label>', for_you=True).filled


def test_you_see_your_name_before_the_site_reads_the_resume(apply, monkeypatch):
    seen = {}
    monkeypatch.setattr(agent, "_wait_for_confirmation", lambda page, *_: seen.update(page.evaluate("window.first")) or False)
    look = """<script>document.querySelector('[name=resume]').addEventListener("change", () => { window.first = {
      name: document.querySelector('[name=name]').value, email: document.querySelector('[name=email]').value, note: document.getElementById("agent-note").innerText}; });</script>"""
    apply(look, for_you=True)
    assert seen == {"name": "Maya Fernandes", "email": "maya@example.com", "note": "The agent is filling in this form. Please wait."}


@pytest.mark.parametrize(
    ("words", "promises"),
    [
        ("Autofill my application", False), ("Autofill with MyGreenhouse", False), ("Autofill from resume", True),
        ("This will auto-fill the fields below. 10MB max file size", True), ("Upload resumes/CVs in seconds with the autofill option.", True),
        ("Autofill my application\nResume/CV", False),
    ],
)  # fmt: skip
def test_the_agent_waits_only_for_a_site_that_reads_the_resume(words, promises):
    assert bool(agent._FILLS_IN.search(words)) == promises


def test_a_site_that_fills_in_only_an_empty_form_gets_it_empty(apply):
    picky = """<p>Upload your resume to auto-fill the fields</p><label>Seniority * <input name="level" required></label>
    <script>document.querySelector('[name=resume]').onchange = () => { if (!document.querySelector('[name=name]').value)
      document.querySelector('[name=level]').value = "Senior Software Engineer"; };</script>"""
    outcome = apply(picky, for_you=True)
    assert outcome.questions == [] and outcome.filled["Full name"] == "Maya Fernandes"
