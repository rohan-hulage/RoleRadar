"""Fills in a public application form in a Chrome window on your computer.

It uses a fresh window with none of your sign-ins. It does not hide that it is automated, and never
answers a bot check. A form that has one is left for you to send.
"""

import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Frame, Page, sync_playwright
from pydantic import BaseModel

WAIT_FOR_YOU_SECONDS = 20 * 60
WAIT_AFTER_SUBMIT_SECONDS = 30
LOOK_FOR_FORM_SECONDS = 10
LOOK_FOR_BOT_CHECK_SECONDS = 5
READ_RESUME_SECONDS = 2.5  # Some sites read the resume and fill in fields themselves.

_CONFIRMED = re.compile(
    r"thank(?:s| you) for (?:applying|your application|submitting)"
    r"|application (?:has been |was |is )?(?:successfully )?(?:submitted|received|sent)|successfully (?:submitted|applied)",
    re.IGNORECASE,
)
_CONFIRMED_PAGE = re.compile(r"/(?:thanks|thank-you|confirmation)/?$")
_BOT_CHECK_PARTS = ", ".join(
    ['[class*="captcha" i]', '[name*="captcha" i]', 'script[src*="captcha" i]', 'script[src*="turnstile" i]']
)
_BOT_CHECK = re.compile(r"recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkoselabs|datadome", re.IGNORECASE)

# Finds every question in a form, and marks its control so it can be filled in.
_READ_FORM = r"""
() => {
  const clean = (text) => (text || "").replace(/\s+/g, " ").trim();
  const shown = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  // Some sites draw the star with styling, so it is not in the text.
  const starred = (box) => [...box.querySelectorAll("label, legend, span")].some((e) => /\brequired|_required/i.test(e.className) || /[*✱]/.test(getComputedStyle(e, "::after").content));
  const skip = (el) => /captcha/i.test(el.name + el.id) || ["hidden", "submit", "button", "image", "reset", "search"].includes(el.type);
  const all = [...document.querySelectorAll("input, select, textarea")].filter((el) => !skip(el));
  const done = new Set(), fields = [];
  for (const el of all) {
    if (done.has(el)) continue;
    const choice = el.type === "radio" || el.type === "checkbox";
    const group = choice && el.name ? all.filter((o) => o.type === el.type && o.name === el.name && o.form === el.form) : [el];
    group.forEach((o) => done.add(o));
    // Copies kept by a page's own scripts, and traps for bots, are not questions.
    if (!choice && el.type !== "file" && (!shown(el) || el.tabIndex < 0 || el.getAttribute("aria-hidden") === "true")) continue;

    const names = el.tagName === "SELECT" ? [...el.options].map((o) => clean(o.text))
      : group.map((o) => clean(o.labels?.[0]?.innerText) || clean(o.getAttribute("aria-label")) || o.value);
    const labelledBy = (el.getAttribute("aria-labelledby") || "").split(" ").map((id) => clean(document.getElementById(id)?.innerText)).join(" ");
    let label = group.length > 1 ? "" : clean(el.labels?.[0]?.innerText) || clean(el.getAttribute("aria-label")) || clean(labelledBy);
    let box = el.parentElement, buttons = [];
    while (box && box !== document.body) {
      if (all.some((o) => !group.includes(o) && box.contains(o) && (o.type === "radio" || o.type === "checkbox" || shown(o)))) break;
      buttons = [...box.querySelectorAll("button")].filter((b) => /^(yes|no)$/i.test(clean(b.innerText)));
      if (!label) {
        const lines = box.innerText.split("\n").map(clean).filter((t) => t && !/^[*✱]$/.test(t));
        label = lines.find((t) => !names.includes(t) && !/^(yes|no|yes\s*no)$/i.test(t)) || "";
      }
      if (label) break;
      box = box.parentElement;
    }
    const near = box ? box.innerText : "";
    const yesNo = el.type === "checkbox" && group.length === 1 && buttons.length === 2 && !shown(el);
    if (choice && !yesNo && !group.some((o) => shown(o) || (o.labels?.[0] && shown(o.labels[0])))) continue;

    const id = String(fields.length);
    if (yesNo) buttons.forEach((b) => b.setAttribute("data-agent", `${id}-${clean(b.innerText).toLowerCase()}`));
    else group.forEach((o, i) => o.setAttribute("data-agent", group.length > 1 ? `${id}-${i}` : id));
    fields.push({
      id,
      label: label.replace(/\s*[*✱]\s*$/, "").slice(0, 300),
      name: `${el.name} ${el.id}`,
      kind: yesNo ? "yesno" : el.tagName === "SELECT" ? "select" : group.length > 1 ? "choices" : choice ? el.type
        : el.getAttribute("role") === "combobox" ? "combobox" : el.type === "file" ? "file" : el.type === "password" ? "password" : "text",
      required: el.required || el.getAttribute("aria-required") === "true" || /[*✱]\s*$/.test(label) || (box !== document.body && (/[*✱]/.test(near.split("\n").slice(0, 3).join(" ")) || starred(box))),
      options: el.tagName === "SELECT" || group.length > 1 ? names : [],
      answered: choice ? group.some((o) => o.checked) : Boolean(el.value),
    });
  }
  return fields;
}
"""


class ApplyError(Exception):
    """The form could not be used. The message is safe to show."""


class ChromeMissing(ApplyError):
    """No form can be opened, so there is no point in trying the next one."""


class PageDidNotOpen(ApplyError):
    """Perhaps only the internet connection, so the job is tried again later."""


class Outcome(BaseModel):
    submitted: bool = False
    pressed_submit: bool = False
    has_bot_check: bool = False
    note: str
    questions: list[str] = []
    filled: dict[str, str] = {}


class _Field(BaseModel):
    id: str
    label: str
    name: str
    kind: str
    required: bool
    options: list[str]
    answered: bool


def form_address(url: str | None, boards: dict[str, str], company: str) -> str | None:
    """Where a job's application form is, or None if the agent cannot apply there.

    `boards` maps a company to its Greenhouse board, for companies that show the form on their own site.
    """
    parts = urlsplit(url or "")
    host, path = parts.hostname or "", parts.path.rstrip("/")
    if parts.scheme != "https":
        return None
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        return f"https://{host}{path.removesuffix('/apply')}/apply"
    if host == "jobs.ashbyhq.com":
        return f"https://{host}{path.removesuffix('/application')}/application"
    if host.endswith(".greenhouse.io"):
        return url
    # Greenhouse's own number for the job is in the company's link, in one of these two places.
    numbers = parse_qs(parts.query).get("gh_jid") or re.findall(r"\d{7,}", parts.path)
    if numbers and (board := boards.get(company)):
        return f"https://job-boards.greenhouse.io/embed/job_app?for={quote(board)}&token={quote(numbers[-1])}"
    return None


def apply_alone(
    address: str,
    answer: Callable[[str], str | None],
    resume: Path,
    report: Callable[[str, str], None],
    before_submit: Callable[[], None],
) -> Outcome:
    """Send the application without you, if nothing on the form needs you.

    The form is checked first. If it has a bot check or a question without an answer,
    nothing is typed and your resume is not uploaded.
    """
    with _open(address, hidden=True) as page:
        form, fields = _open_form(page)
        report("open form", f"Found {len(fields)} questions.")
        if _bot_check_appears(page):
            return Outcome(note="The form has a bot check, so only you can send it.", has_bot_check=True)
        if questions := [_name(f) for f in fields if f.required and not _can_answer(f, answer)]:
            return Outcome(note=_needs_answers(questions), questions=questions)

        already_said = _confirmations(page)
        filled, fields = _fill_in(page, form, answer, resume)
        report("fill in form", f"Filled in: {', '.join(filled)}.")
        if questions := [_name(f) for f in fields if f.required and not _is_done(f, filled)]:
            return Outcome(note=_needs_answers(questions), questions=questions)
        if _has_bot_check(page):  # Some only load once you start typing.
            return Outcome(note="The form has a bot check, so only you can send it.", has_bot_check=True)

        before_submit()
        form.locator("button:visible, input[type=submit]:visible").filter(has_text=_SUBMIT_TEXT).last.click()
        report("submit", "Pressed Submit.")
        sent = _wait_for_confirmation(page, already_said, threading.Event(), WAIT_AFTER_SUBMIT_SECONDS)
        return Outcome(submitted=sent, pressed_submit=True, note="The site confirmed it." if sent else "", filled=filled)


def open_for_you(
    address: str,
    answer: Callable[[str], str | None],
    resume: Path,
    report: Callable[[str, str], None],
    stop: threading.Event,
    hidden: bool = False,
    wait_seconds: float = WAIT_FOR_YOU_SECONDS,
) -> Outcome:
    """Fill in what is known in a window you can see, then wait for you to finish the form and press Submit."""
    with _open(address, hidden) as page:
        form, fields = _open_form(page)
        report("open form", f"Found {len(fields)} questions.")
        already_said = _confirmations(page)
        filled, fields = _fill_in(page, form, answer, resume)
        report("fill in form", f"Filled in: {', '.join(filled) or 'nothing'}.")
        questions = [_name(f) for f in fields if f.required and not _is_done(f, filled)]
        left = f"answer what is left ({len(questions)}), then " if questions else ""
        report("wait for you", f"In the Chrome window, {left}press Submit.")
        sent = _wait_for_confirmation(page, already_said, stop, wait_seconds)
        note = "The agent filled in the form and you sent it." if sent else "You opened the form, but it was not sent."
        return Outcome(submitted=sent, note=note, filled=filled, questions=[] if sent else questions)


@contextmanager
def _open(address: str, hidden: bool) -> Iterator[Page]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=hidden)
        except BrowserError as error:
            raise ChromeMissing("Google Chrome could not be opened. Install it, then try again.") from error
        page = browser.new_page() if hidden else browser.new_page(no_viewport=True)
        try:
            try:
                page.goto(address, wait_until="domcontentloaded", timeout=30_000)
            except BrowserError as error:
                raise PageDidNotOpen("The application page did not open.") from error
            yield page
        except BrowserError as error:
            if page.is_closed() or not browser.is_connected():
                raise ApplyError("The window was closed before the application was sent.") from error
            raise ApplyError("The page did not work as expected. Apply on the site yourself.") from error
        finally:
            browser.close()


def _open_form(page: Page) -> tuple[Frame, list[_Field]]:
    form = _find_form(page)
    if form is None:
        raise ApplyError("There is no application form on this page. The job may be closed, or it needs an account.")
    fields = _read(form)
    if any(field.kind == "password" for field in fields):
        raise ApplyError("This site needs an account. Sign in and apply there yourself.")
    return form, fields


def _fill_in(page: Page, form: Frame, answer: Callable, resume: Path) -> tuple[dict[str, str], list[_Field]]:
    """Returns what was filled in, and the form as it looks afterwards."""
    filled, fields = {}, _read(form)
    if upload := _resume_field(fields):
        _control(form, upload.id).set_input_files(resume)
        filled["Resume"] = resume.name
        page.wait_for_timeout(READ_RESUME_SECONDS * 1000)
        fields = _read(form)
    for field in fields:
        value = answer(field.label) if field.kind != "file" else None
        if value and _fill(form, field, value):
            filled[field.label] = value
    return filled, _read(form)  # An answer can bring up more questions.


def _name(field: _Field) -> str:
    return field.label or "A question without a name"


def _can_answer(field: _Field, answer: Callable[[str], str | None]) -> bool:
    if field.kind == "file":
        return _resume_field([field]) is not None
    return field.answered or answer(field.label) is not None


def _needs_answers(questions: list[str]) -> str:
    return f"The form asks {len(questions)} question{'s' if len(questions) > 1 else ''} the agent cannot answer for you."


def _bot_check_appears(page: Page) -> bool:
    """Bot checks often load a few seconds after the form."""
    for _ in range(int(LOOK_FOR_BOT_CHECK_SECONDS * 2)):
        if _has_bot_check(page):
            return True
        page.wait_for_timeout(500)
    return _has_bot_check(page)


_SUBMIT_TEXT = re.compile(r"^\s*(submit|send|apply)\b", re.IGNORECASE)


def _find_form(page: Page) -> Frame | None:
    """The frame with an application form: one that asks for a resume, or for a password."""
    for _ in range(int(LOOK_FOR_FORM_SECONDS * 2)):
        for frame in page.frames:
            fields = [] if _BOT_CHECK.search(frame.url) else _read(frame)
            if any(field.kind == "password" for field in fields) or _resume_field(fields):
                return frame
        page.wait_for_timeout(500)
    return None


def _read(frame: Frame) -> list[_Field]:
    try:
        return [_Field(**field) for field in frame.evaluate(_READ_FORM)]
    except BrowserError:  # The frame was replaced while the page was loading.
        return []


def _resume_field(fields: list[_Field]) -> _Field | None:
    def asks_for_resume(text: str) -> bool:
        return bool(re.search(r"resume|résumé|\bcv\b", text, re.I)) and not re.search(r"cover|autofill", text, re.I)

    files = [field for field in fields if field.kind == "file"]
    named = [field for field in files if asks_for_resume(field.name)]
    return next(iter(named or [field for field in files if asks_for_resume(field.label)]), None)


def _control(frame: Frame, name: str):
    return frame.locator(f'[data-agent="{name}"]')


def _fill(frame: Frame, field: _Field, value: str) -> bool:
    """Returns False if the form does not offer this answer. Nothing else is chosen in its place."""
    control = _control(frame, field.id)
    try:
        if field.kind == "text":
            control.fill(value, timeout=3000)
            return True
        if field.kind == "combobox":
            return _choose_from_list(frame, control, value)
        if field.kind == "checkbox":
            if value.lower() == "yes":
                control.check(timeout=3000, force=True)
            return value.lower() in ("yes", "no")
        if field.kind == "yesno":
            if value.lower() in ("yes", "no"):
                _control(frame, f"{field.id}-{value.lower()}").click(timeout=3000)
            return value.lower() in ("yes", "no")
        position = next((i for i, name in enumerate(field.options) if name.lower() == value.lower()), None)
        if position is None:
            return False
        if field.kind == "select":
            control.select_option(index=position, timeout=3000)
        else:
            _control(frame, f"{field.id}-{position}").check(timeout=3000, force=True)
        return True
    except BrowserError:
        if frame.page.is_closed():
            raise
        return False


def _choose_from_list(frame: Frame, control, value: str) -> bool:
    control.click(timeout=3000)
    control.fill(value, timeout=3000)
    options = frame.locator('[role="option"]:visible')
    for _ in range(12):  # Some lists are looked up online.
        frame.page.wait_for_timeout(250)
        names = [name.strip().lower() for name in options.all_inner_texts()]
        for i, name in enumerate(names):
            if name == value.lower() or re.match(rf"{re.escape(value.lower())}\s*[,+(]", name):
                options.nth(i).click(timeout=3000)
                return True
    control.fill("", timeout=3000)
    control.press("Escape")
    return False


def _is_done(field: _Field, filled: dict[str, str]) -> bool:
    if field.kind == "file":
        return "Resume" in filled and _resume_field([field]) is not None
    return field.label in filled or field.answered


def _has_bot_check(page: Page) -> bool:
    if any(_BOT_CHECK.search(frame.url) for frame in page.frames):
        return True
    return any(frame.locator(_BOT_CHECK_PARTS).count() for frame in page.frames)


def _confirmations(page: Page) -> int:
    total = 0
    for frame in page.frames:
        try:
            total += len(_CONFIRMED.findall(frame.evaluate("() => document.body ? document.body.innerText : ''")))
        except BrowserError:
            continue  # The frame is loading or has gone.
    return total


def _wait_for_confirmation(page: Page, already_said: int, stop: threading.Event, seconds: float) -> bool:
    ends = time.monotonic() + seconds
    while time.monotonic() < ends and not stop.is_set():
        if page.is_closed():
            return False
        # Words that were already on the page before confirm nothing.
        if _CONFIRMED_PAGE.search(urlsplit(page.url).path) or _confirmations(page) > already_said:
            return True
        page.wait_for_timeout(500)
    return False
