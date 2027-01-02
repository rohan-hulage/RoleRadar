"""Fills in a public application form in a Chrome window.

It uses a fresh window with none of your sign-ins. It does not hide that it is automated, and never
answers a bot check. A form that has one is left for you to send.
"""

import os
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, quote, urlsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Frame, Page, sync_playwright
from playwright.sync_api import TimeoutError as BrowserTimeout
from pydantic import BaseModel

from roleradar.choices import is_one_time, plain
from roleradar.models import Question
from roleradar.screen import HEIGHT, WIDTH

SEARCH_LIST_SECONDS = 3
LEFT_ALONE_SECONDS = 3 * 60 * 60  # A window you do not touch is closed after this. What you typed is kept.
WAIT_AFTER_SUBMIT_SECONDS = 30
LOOK_FOR_FORM_SECONDS = 10
LOOK_FOR_BOT_CHECK_SECONDS = 5
SETTLE_SECONDS = 8  # A page that is still starting drops what it is given, so it gets up to this long.
ATTACH_WAITS = (0, 2, 4)  # Seconds before each try to attach the resume.
SEE_RESUME_SECONDS = 6  # For the page to show that it took the file.
FILL_ROUNDS = 5
READ_RESUME_SECONDS = 2.5  # Some sites read the resume and fill in fields themselves.
READING_SECONDS = 15  # And say so while they do.
KEEP_SECONDS = 1  # A site that is still reading the resume can drop what was typed, so the agent looks again after this.
# The site promises to fill in the form from the resume. "Autofill my application" alone is a button for people with an account.
_FILLS_IN = re.compile(r"\bauto-?fill[^\n]*\b(?:resume|cv|fields)\b|\b(?:resume|cv)s?\b[^\n]*\bauto-?fill", re.IGNORECASE)
_STILL_READING = re.compile(r"\b(?:analy[sz]ing|uploading|parsing|processing|autofilling)\b[^\n]{0,20}(?:…|\.\.\.)", re.IGNORECASE)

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
  // Lists drawn by scripts show the choice beside the box and not in it.
  const chosen = (el) => {
    for (let box = el.parentElement; box && !all.some((o) => o !== el && shown(o) && box.contains(o)); box = box.parentElement) {
      const choice = box.querySelector('[class*="single-value" i], [class*="singleValue"], [class*="multi-value" i], [class*="multiValue"]');
      if (choice) return clean(choice.innerText);
    }
    return el.value;
  };
  const star = /\s*[*✱]\s*(required)?\s*$/i;
  // "₹", "(+91)" and "-None-" are parts of a field, and not its question.
  const worded = (text) => /\p{L}{2}/u.test(text) && !/^-none-$/i.test(text);
  // A box that only shows a unit, such as "INR" or "Years".
  const isUnit = (el) => el.readOnly && el.value && !el.getAttribute("role") && !el.getAttribute("aria-haspopup");
  const skip = (el) => /captcha/i.test(el.name + el.id) || ["hidden", "submit", "button", "image", "reset", "search"].includes(el.type) || isUnit(el);
  const all = [...document.querySelectorAll("input, select, textarea")].filter((el) => !skip(el));
  const linesOf = (box) => box.innerText.split("\n").map(clean).filter(Boolean);
  // "INR" or "₹" beside the box: the amount is asked in rupees.
  const inRupees = (el) => {
    for (let box = el.parentElement; box && !all.some((o) => o !== el && shown(o) && o.tabIndex >= 0 && box.contains(o)); box = box.parentElement) {
      if ([...linesOf(box), ...[...box.querySelectorAll("input")].filter(isUnit).map((o) => o.value)].some((t) => /^(₹|INR|Rs\.?)$/.test(t))) return true;
    }
    return false;
  };
  // Lists without any input inside, drawn by a script.
  const drawn = [...document.querySelectorAll("[role=combobox]")].filter((el) => !/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) && shown(el) && !el.closest(".select2") && !el.querySelector("input"));
  const picked = (el) => (el.hasAttribute("data-placeholder") || /^(-none-|(please )?(select|choose)\b.*|[^\p{L}\p{N}]*)$/iu.test(clean(el.innerText)) ? "" : clean(el.innerText));
  const done = new Set(), fields = [];
  const isChoice = (el) => el.type === "radio" || el.type === "checkbox";
  // Copies kept by a page's own scripts, and traps for bots, are not questions.
  const isCopy = (el) => !el.classList.contains("select2-hidden-accessible") && !isChoice(el) && el.type !== "file" && (!shown(el) || el.tabIndex < 0 || el.getAttribute("aria-hidden") === "true");
  const inOrder = [...all, ...drawn].sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  for (const el of inOrder) {
    if (done.has(el)) continue;
    const isDrawn = drawn.includes(el);
    const choice = isChoice(el);
    const group = choice && el.name ? all.filter((o) => o.type === el.type && o.name === el.name && o.form === el.form) : [el];
    group.forEach((o) => done.add(o));
    if (isCopy(el)) continue;

    const names = el.tagName === "SELECT" ? [...el.options].map((o) => clean(o.text))
      : group.map((o) => clean(o.labels?.[0]?.innerText) || clean(o.getAttribute("aria-label")) || o.value);
    const labelledBy = (el.getAttribute("aria-labelledby") || "").split(" ").map((id) => clean(document.getElementById(id)?.innerText)).join(" ");
    let label = group.length > 1 ? "" : clean(el.labels?.[0]?.innerText) || clean(el.getAttribute("aria-label")) || clean(labelledBy);
    if (!choice && !worded(label)) label = "";
    let box = el.parentElement, buttons = [];
    while (box && box !== document.body) {
      const others = isDrawn ? inOrder : all;
      if (others.some((o) => !group.includes(o) && box.contains(o) && (isChoice(o) || (shown(o) && !isCopy(o))))) break;
      buttons = [...box.querySelectorAll("button")].filter((b) => /^(yes|no)$/i.test(clean(b.innerText)));
      if (!label) {
        const inLists = [...box.querySelectorAll("[role=combobox]")].map((e) => clean(e.innerText));
        const lines = linesOf(box).filter((t) => (choice ? !/^[*✱]$/.test(t) : worded(t) && !inLists.includes(t)));
        label = lines.find((t) => !names.includes(t) && !/^(yes|no|yes\s*no)$/i.test(t)) || "";
      }
      if (label) break;
      box = box.parentElement;
    }
    if (!label && !choice && worded(el.placeholder || "")) label = clean(el.placeholder);
    const isCode = !label && names.length > 9 && names.filter((t) => /^\+\d[\d-]*$/.test(t)).length > names.length - 3;
    if (isCode) label = "Country code";  // Of the phone number beside it.
    if (isDrawn && !label) continue;  // Part of another field, such as the country of a phone number.
    // "I agree" alone does not say to what, and "Attach" does not say what.
    const heading = el.type === "checkbox" && group.length === 1 ? el.closest("fieldset")?.querySelector("legend")
      : el.type === "file" ? document.getElementById(el.closest("[role=group]")?.getAttribute("aria-labelledby")) : null;
    const headed = clean(heading?.innerText);
    if (headed && headed !== label) label = el.type === "file" ? headed : `${headed.replace(/\s*[*✱]\s*$/, "")}: ${label}`;
    const near = box ? box.innerText : "";
    const yesNo = el.type === "checkbox" && group.length === 1 && buttons.length === 2 && !shown(el);
    if (choice && !yesNo && !group.some((o) => shown(o) || (o.labels?.[0] && shown(o.labels[0])))) continue;

    const pressed = yesNo && buttons.find((b) => b.getAttribute("aria-pressed") === "true" || /(?:^|[\s_-])(?:active|selected)/i.test(b.className));
    if (/salary|\bctc\b|compensation/i.test(label) && !choice && el.tagName === "INPUT" && !label.includes("₹") && inRupees(el)) label = label.replace(/(\s*[*✱].*)?$/, " (₹)$1");
    const id = String(fields.length);
    if (yesNo) buttons.forEach((b) => b.setAttribute("data-agent", `${id}-${clean(b.innerText).toLowerCase()}`));
    else group.forEach((o, i) => o.setAttribute("data-agent", group.length > 1 ? `${id}-${i}` : id));
    fields.push({
      id,
      label: label.replace(/^required[.:]\s+/i, "").replace(star, "").slice(0, 300),
      name: `${el.name || ""} ${el.id}`,
      kind: yesNo ? "yesno" : el.tagName === "SELECT" ? "select" : group.length > 1 ? "choices" : choice ? el.type
        : isDrawn || el.getAttribute("role") === "combobox" ? "combobox" : el.type === "file" ? "file" : el.type === "password" ? "password" : "text",
      required: isCode || el.required || el.getAttribute("aria-required") === "true" || star.test(label) || (box !== document.body && (/[*✱]/.test(near.split("\n").slice(0, 3).join(" ")) || starred(box))),
      options: el.tagName === "SELECT" || group.length > 1 ? names : [],
      many: group.length > 1 && el.type === "checkbox",
      answered: choice ? group.some((o) => o.checked) || Boolean(pressed) : Boolean(isDrawn ? picked(el) : chosen(el)),
      value: yesNo ? clean(pressed?.innerText) || (el.checked ? "Yes" : "") : choice ? names.filter((_, i) => group[i].checked).join(", ") : el.tagName === "SELECT" ? clean(el.selectedOptions[0]?.text)
        : el.type === "file" || el.type === "password" ? "" : isDrawn ? picked(el) : chosen(el),
      long: el.tagName === "TEXTAREA",
      adds: /\badd\b.*\bskills?\b/i.test(el.placeholder || ""),
    });
  }
  return fields;
}
"""


# Shows you in the window what is left to do. [[question, colour]], and the words of the note.
_MARK = r"""
([marks, note]) => {
  const shown = (el) => el.getClientRects().length > 0 && el.offsetWidth > 20;
  document.querySelectorAll("[data-agent-mark]").forEach((el) => { el.style.outline = ""; el.removeAttribute("data-agent-mark"); });
  for (const [id, colour] of marks) {
    const parts = [...document.querySelectorAll("[data-agent]")].filter((el) => el.dataset.agent === id || el.dataset.agent.startsWith(id + "-"));
    let box = parts[0];
    while (box && box !== document.body && !(shown(box) && parts.every((el) => box.contains(el)))) box = box.parentElement;
    if (!box || box === document.body) continue;
    box.style.outline = `3px solid ${colour}`;
    box.style.outlineOffset = "2px";
    box.setAttribute("data-agent-mark", "");
  }
  let bar = document.getElementById("agent-note");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "agent-note";
    bar.style.cssText = "position:fixed;left:12px;bottom:12px;z-index:2147483647;max-width:340px;padding:10px 14px;border-radius:8px;"
      + "background:#1f2937;color:#fff;font:14px/1.4 system-ui,sans-serif;pointer-events:none;white-space:pre-line";
    document.body.append(bar);
  }
  bar.textContent = note;
}
"""
TODO, CHECK = "#f97316", "#3b82f6"  # Orange and blue.
_NOTHING_CHOSEN = re.compile(r"\W*(?:please )?(?:select|choose)\b.*|\W+$", re.IGNORECASE)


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
    options: dict[str, list[str]] = {}  # The choices of those questions that have some.
    long: list[str] = []  # Those that ask for a text about this job.
    filled: dict[str, str] = {}
    learned: dict[str, str] = {}  # What you filled in yourself, for the next form that asks the same.


class Answerer(Protocol):
    def prepare(self, questions: list[Question]) -> None: ...

    def get(self, question: Question) -> str | None: ...

    def others(self, question: Question) -> list[str]: ...

    def is_stated(self, value: str) -> bool: ...

    def needs_look(self, question: Question) -> bool: ...

    def is_introduction(self, question: Question) -> bool: ...


class _Field(BaseModel):
    id: str
    label: str
    name: str
    kind: str
    required: bool
    options: list[str]
    answered: bool
    value: str
    long: bool
    many: bool = False  # Several choices can be ticked.
    adds: bool = False  # Each text typed here becomes one part of a list, so the list itself cannot be typed here.
    copy_no: int = 0  # Counts the questions before it with the same words and name.

    @property
    def key(self) -> str:
        """Two questions of one form can have the same words, and even the same name."""
        return f"{self.label}|{self.name}{f' {self.copy_no}' if self.copy_no else ''}"

    @property
    def question(self) -> Question:
        if self.kind == "checkbox":
            return Question(text=self.label, kind="tick", required=self.required)
        options = ["Yes", "No"] if self.kind == "yesno" else [name for name in self.options if name and not _NOTHING_CHOSEN.match(name)]
        kind = "choice" if options else "long" if self.long else "text"
        return Question(text=self.label, options=options, kind=kind, many=self.many, required=self.required)


def form_address(url: str | None, boards: dict[str, str], company: str, source: str) -> str | None:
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
    if host.endswith(".keka.com") and (job := re.fullmatch(r"/careers/(?:jobdetails|applyjob)/(\d+)", path)):
        return f"https://{host}/careers/applyjob/{job[1]}"
    if host.endswith((".zohorecruit.in", ".zohorecruit.com")) and re.match(r"/jobs/Careers/\d+", path):
        return f"https://{host}{path}"
    # Some companies show their Teamtailor jobs under a name of their own. The link then comes from Teamtailor's list.
    if (host.endswith(".teamtailor.com") or source == "Teamtailor") and (job := re.match(r"/jobs/\d+[^/]*", path)):
        return f"https://{host}{job[0]}/applications/new"
    if host.endswith(".greenhouse.io"):
        return url
    # Greenhouse's own number for the job is in the company's link, in one of these two places. A number in the path of
    # another site, such as LinkedIn, is that site's own.
    numbers = parse_qs(parts.query).get("gh_jid") or (re.findall(r"\d{7,}", parts.path) if source == "Greenhouse" else [])
    if numbers and (board := boards.get(company)):
        return f"https://job-boards.greenhouse.io/embed/job_app?for={quote(board)}&token={quote(numbers[-1])}"
    return None


def apply_alone(
    address: str,
    answers: Answerer,
    resume: Path,
    report: Callable[[str, str], None],
    before_submit: Callable[[], None],
) -> Outcome:
    """Send the application without you, if nothing on the form needs you.

    The form is checked first. With a bot check, or a choice that only you can make, nothing is typed and your resume is not
    uploaded. Otherwise the resume comes first, because many sites read it and fill in fields themselves. If a question is
    still left then, nothing is sent.
    """
    with _open(address, hidden=True) as page:
        form = _open_form(page)
        fields = form.read()
        report("open form", f"Found {len(fields)} questions.")
        has_bot_check = _bot_check_appears(page)
        already_said = _confirmations(page)
        left = form.left(fields, answers)
        # What is left is noted for a form with a bot check too, so that you can answer it before you open the form.
        if has_bot_check:
            return _for_you(_BOT_CHECK_NOTE, left, has_bot_check=True)
        if any(field.kind != "text" for field in left):  # No site chooses or agrees for you because of a resume.
            return _for_you(_NEEDS_ANSWERS, left)
        if not form.attach(resume):
            return Outcome(note=_NOT_ATTACHED)
        if left := form.left(form.read(), answers):
            return _for_you(_NEEDS_ANSWERS, left)

        filled = form.fill_in(answers)
        form.report(answers, report)
        # What the site made of the resume is sent only if your resume says it.
        if left := [field for field in form.read() if (field.required and not form.is_done(field)) or form.is_doubtful(field, answers)]:
            return _for_you(_NEEDS_ANSWERS, left)
        if _has_bot_check(page):  # Some only load once you start typing.
            return Outcome(note=_BOT_CHECK_NOTE, has_bot_check=True)

        before_submit()
        form.frame.locator("button:visible, input[type=submit]:visible").filter(has_text=_SUBMIT_TEXT).last.click()
        report("submit", "Pressed Submit.")
        sent = _wait_for_confirmation(page, already_said, threading.Event(), WAIT_AFTER_SUBMIT_SECONDS)
        return Outcome(submitted=sent, pressed_submit=True, note="The site confirmed it." if sent else "", filled=filled)


def open_for_you(
    address: str,
    answers: Answerer,
    resume: Path,
    report: Callable[[str, str], None],
    stop: threading.Event,
    typed: dict[str, str] | None = None,
    keep: Callable[[dict[str, str], Outcome], None] = lambda typed, left: None,
    hidden: bool = False,
    wait_seconds: float = LEFT_ALONE_SECONDS,
    display: str | None = None,
) -> Outcome:
    """Fill in what is known in a window you can see, then wait for you to finish the form and press Submit.

    `typed` is what you typed in this form before, by the key of the question. `keep` is given it again after each change,
    with what is left to answer. So nothing is lost if the window closes. `display` is the screen to use, if this computer
    has none of its own.
    """
    typed = dict(typed or {})
    with _open(address, hidden, display) as page:
        form = _open_form(page)
        already_said = _confirmations(page)
        form.tell("The agent is filling in this form. Please wait.")
        form.introduce(answers)
        report("open form", f"Found {len(form.look())} questions.")
        if form.attach(resume):
            report("attach resume", f"The form shows {resume.name}.")
        else:
            report("attach resume", _NOT_ATTACHED)
        form.fill_in(answers, typed=typed)  # What is known at once, so that you see progress.
        answers.prepare([field.question for field in form.read() if _is_asked(field) and not form.is_done(field)])
        filled = form.fill_in(answers, replace=False, typed=typed)
        form.report(answers, report)
        left = [field for field in form.read() if field.required and not form.is_done(field)]
        todo = f"answer what is left ({len(left)}, in orange), check the answers, then" if left else "check the answers, then"
        report("wait for you", f"In the Chrome window, {todo} press Submit. What you type is saved, so you can also go on later.")

        fields = form.seen()
        check = {field.key for field in fields if form.is_doubtful(field, answers) or form.is_written(field, answers)}
        form.mark(fields, left, check, scroll=True)
        seen = {field.key: field.value for field in fields}
        keep(typed, _for_you("", left))

        def watch() -> bool:
            """Whether you changed anything."""
            nonlocal fields, left
            now = form.seen()
            changed = [field for field in now if field.value != seen.get(field.key, "")]
            if not now or not changed:
                return False
            fields = now
            left = [field for field in now if field.required and not form.is_done(field)]
            for field in changed:
                seen[field.key] = field.value
                check.discard(field.key)
                if field.answered and _is_kept(field):
                    _remember(field, now, typed)
            keep(typed, _for_you("", left))
            form.mark(now, left, check)
            return True

        try:
            sent = _wait_for_confirmation(page, already_said, stop, wait_seconds, watch)
        except BrowserError:
            if not page.is_closed() and page.context.browser.is_connected():
                raise
            sent = False  # You closed the window.
        if sent:
            learned = {f.label: typed[f.key] for f in fields if f.label and f.answered and f.key in typed and f.kind != "yesno" and not f.long}
            note = "The agent filled in the form and you sent it."
            return Outcome(submitted=True, note=note, filled=filled, learned=learned)
        return _for_you(NOT_SENT, left).model_copy(update={"filled": filled})


@contextmanager
def _open(address: str, hidden: bool, display: str | None = None) -> Iterator[Page]:
    place = {"env": os.environ | {"DISPLAY": display}, "args": ["--window-position=0,0", f"--window-size={WIDTH},{HEIGHT}"]} if display else {}
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", headless=hidden, **place)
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


class _Form:
    """The application form on a page, and what was put in it."""

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.done: dict[str, str] = {}  # What the agent filled in, by question.
        self.filled: dict[str, str] = {}
        self.by_site: dict[str, str] = {}  # What the site filled in after it read the resume.
        self._before: dict[str, str] = {}  # What the fields held before that.
        self._promised = False  # The site says that it fills in the form from the resume.
        self.corrected: list[str] = []
        self._choices: dict[str, list[str]] = {}

    def look(self) -> list[_Field]:
        return _read(self.frame)

    def read(self) -> list[_Field]:
        """The questions, with the choices of lists that have to be opened to see them."""
        fields = self.look()
        for field in fields:
            if field.kind == "combobox":
                if field.key not in self._choices:
                    # Lists of schools show only the first ones, so they are always searched by typing.
                    searched = _SCHOOL_PART.match(field.label) and "school" in f"{field.label} {field.name}".lower()
                    self._choices[field.key] = [] if searched else _open_list(self.frame, field)
                field.options = self._choices[field.key]
        return fields

    def seen(self) -> list[_Field]:
        """The questions as they are now. No list is opened, because you may be working on the form."""
        fields = self.look()
        for field in fields:
            field.options = field.options or self._choices.get(field.key, [])
        return fields

    def introduce(self, answers: Answerer) -> None:
        """Your name and email at once, because reading the resume can take a site a while and you are watching.

        They are not noted as done, so they are checked again after the site has read the resume. A site that promises to fill
        in the form gets it empty, because some, such as Keka, otherwise leave it as it is.
        """
        if _FILLS_IN.search(_words_on(self.frame)):
            return
        for field in self.look():
            if field.kind == "text" and not field.answered and answers.is_introduction(field.question):
                _fill(self.frame, field, answers.get(field.question) or "")

    def tell(self, note: str) -> None:
        with suppress(BrowserError):  # Only a help for you, so a page that does not allow it changes nothing.
            self.frame.evaluate(_MARK, [[], note])

    def attach(self, resume: Path) -> bool:
        """True once the page shows the file. The site may then fill in fields by itself, which is noted."""
        self._before = {field.key: field.value for field in self.look()}
        self._promised = bool(_FILLS_IN.search(_words_on(self.frame)))  # Some sites take these words away after the upload.
        self._autofill(resume)
        attached = self._attach(resume)
        self.by_site = self._new_values()
        return attached

    def _new_values(self) -> dict[str, str]:
        return {f.key: f.value for f in self.look() if _is_asked(f) and f.answered and f.value != self._before.get(f.key, "")}

    def _autofill(self, resume: Path) -> None:
        """Some forms have a box of their own for this: "Upload your resume here to autofill key application fields"."""
        box = next((f for f in self.look() if f.kind == "file" and re.search(r"auto-?fill", f"{f.label} {f.name}", re.IGNORECASE)), None)
        if box is None:
            return
        with suppress(BrowserError):  # The form can also be filled in without it.
            _control(self.frame, box.id).set_input_files(resume)
            self._let_it_read()

    def _let_it_read(self) -> None:
        self.frame.page.wait_for_timeout(READ_RESUME_SECONDS * 1000)
        for _ in range(READING_SECONDS):
            if not _STILL_READING.search(_words_on(self.frame)) and (not self._promised or self._new_values()):
                break
            self.frame.page.wait_for_timeout(1000)

    def _attach(self, resume: Path) -> bool:
        """A page that is still starting can drop the file, so it is tried again."""
        page, before = self.frame.page, _times_shown(self.frame, resume)
        for wait in ATTACH_WAITS:
            page.wait_for_timeout(wait * 1000)
            upload = _resume_field(self.look())
            if upload is None:
                break
            if _shown_beside(self.frame, upload.id, resume):  # The box to autofill the form has attached it too.
                self.filled["Resume"] = resume.name
                return True
            _control(self.frame, upload.id).set_input_files(resume)
            for _ in range(int(SEE_RESUME_SECONDS * 2)):
                page.wait_for_timeout(500)
                if self._took(resume, before, upload.id):
                    self._let_it_read()
                    self.filled["Resume"] = resume.name
                    return True
        return False

    def _took(self, resume: Path, before: int, upload: str) -> bool:
        return _times_shown(self.frame, resume) > before or _holds_file(self.frame, upload)

    def fill_in(self, answers: Answerer, replace: bool = True, typed: dict[str, str] | None = None) -> dict[str, str]:
        """Answers what it can, until nothing changes. An answer can bring up more questions, or be dropped by the page.

        With `replace`, your own details also replace what the site read from the resume by itself.
        What you `typed` in this form before comes first.
        """
        for round_no in range(FILL_ROUNDS):
            if round_no:
                self.frame.page.wait_for_timeout(KEEP_SECONDS * 1000)
            # Lists take seconds to open, and you are watching, so everything else comes first.
            fields = self.read() if round_no else [field for field in self.look() if field.kind != "combobox"]
            changed = False
            for field in fields:
                keep = self.is_done(field) and (field.key in self.done or not replace)
                if keep:
                    continue
                known = answers.get(field.question) if _is_asked(field) else None
                others = answers.others(field.question) if known else []
                before = _typed_before(field, fields, typed or {})
                if (best := before or known) and _says_same(field, best):  # The site read this from the resume, and it is right.
                    self.done[field.key] = self.filled[_name(field)] = field.value
                    continue
                for each in filter(None, [before, known, *others]):
                    if _fill(self.frame, field, each):
                        if field.key in self.by_site and field.key not in self.done:
                            self.corrected.append(_name(field))
                        self.done[field.key] = self.filled[_name(field)] = each
                        changed = True
                        break
            if round_no and not changed:
                break
        for field in self.look():  # Only what the page has kept counts.
            if field.key in self.done and not self.is_done(field):
                del self.done[field.key]
                self.filled.pop(_name(field), None)
        return self.filled

    def report(self, answers: Answerer, report: Callable[[str, str], None]) -> None:
        """What was filled in, and what became of the fields that the site filled in from the resume."""
        report("fill in form", f"Filled in: {', '.join(self.filled) or 'nothing'}.")
        if self.by_site:
            said = [f"The site filled in {len(self.by_site)} fields from the resume."]
            if self.corrected:
                said.append(f"Corrected: {', '.join(self.corrected)}.")
            if doubtful := [_name(field) for field in self.look() if self.is_doubtful(field, answers)]:
                said.append(f"Not in your resume, so check: {', '.join(doubtful)}.")
            report("check form", " ".join(said))

    def mark(self, fields: list[_Field], left: list[_Field], check: set[str], scroll: bool = False) -> None:
        """Outline what is left for you in orange, and what to check in blue."""
        todo = [field for field in fields if field.key in {each.key for each in left}]
        look = [field for field in fields if field.key in check and field not in todo]
        lines = [f"The agent filled in {len(self.filled)} fields."] if self.filled else []
        lines += [f"{len(todo)} left to answer, in orange." if todo else "Nothing required is left."]
        lines += [f"{len(look)} to check, in blue."] if look else []
        marks = [[field.id, TODO] for field in todo] + [[field.id, CHECK] for field in look]
        with suppress(BrowserError):  # Only a help for you, so a page that does not allow it changes nothing.
            self.frame.evaluate(_MARK, [marks, "\n".join([*lines, "Read the form, then press Submit yourself."])])
            if scroll and marks:
                self.frame.locator("[data-agent-mark]").first.scroll_into_view_if_needed(timeout=2000)

    def is_doubtful(self, field: _Field, answers: Answerer) -> bool:
        """The site filled this in from the resume, but your resume and answers do not say it."""
        return field.key in self.by_site and field.key not in self.done and field.value == self.by_site[field.key] and not answers.is_stated(field.value)

    def is_written(self, field: _Field, answers: Answerer) -> bool:
        """The agent worked this out or wrote it for you."""
        return field.key in self.done and field.value == self.done[field.key] and answers.needs_look(field.question)

    def is_right(self, field: _Field, answers: Answerer) -> bool:
        return field.answered and not self.is_doubtful(field, answers)

    def left(self, fields: list[_Field], answers: Answerer) -> list[_Field]:
        """The required questions that have no answer yet, and that the agent cannot answer."""
        required = [field for field in fields if field.required]
        answers.prepare([field.question for field in required if _is_asked(field) and not self.is_right(field, answers)])
        return [field for field in required if not self.can_answer(field, answers)]

    def can_answer(self, field: _Field, answers: Answerer) -> bool:
        if field.kind == "file":
            return _resume_field([field]) is not None
        return self.is_right(field, answers) or answers.get(field.question) is not None

    def is_done(self, field: _Field) -> bool:
        if field.kind == "file":
            return _resume_field([field]) is not None and "Resume" in self.filled
        # Some lists and buttons do not show their choice in a way that can be read back.
        unreadable = field.kind in ("combobox", "yesno", "checkbox")
        return field.answered or (unreadable and field.key in self.done)


_BOT_CHECK_NOTE = "The form has a bot check, so only you can send it."
_NEEDS_ANSWERS = "The form asks something the agent cannot answer for you."
NOT_SENT = "You started this form, but have not sent it. What you typed is saved."
_NOT_ATTACHED = "The site did not take the resume file, so attach it yourself."


_NO_COOKIES = re.compile(r"^\s*(?:decline|reject)(?= \S)(?: all)?(?: (?:non-?|un)(?:necessary|essential))?(?: cookies)?\s*$", re.IGNORECASE)


def _open_form(page: Page) -> _Form:
    frame = _find_form(page)
    if frame is None:
        raise ApplyError("There is no application form on this page. The job may be closed, or it needs an account.")
    with suppress(BrowserTimeout):  # Some pages never go quiet.
        page.wait_for_load_state("networkidle", timeout=SETTLE_SECONDS * 1000)
    with suppress(BrowserError):  # A notice about cookies can cover the form.
        decline = page.get_by_role("button", name=_NO_COOKIES)
        if decline.count() == 1:
            decline.click(timeout=2000)
    form = _Form(_find_form(page) or frame)
    if any(field.kind == "password" for field in form.look()):
        raise ApplyError("This site needs an account. Sign in and apply there yourself.")
    return form


def _times_shown(frame: Frame, file: Path) -> int:
    """Some sites show the name of the file in a box that looks like a field."""
    boxes = frame.evaluate("() => [...document.querySelectorAll('input')].filter((e) => !['file', 'hidden'].includes(e.type)).map((e) => e.value).join('\\n')")
    return f"{_words_on(frame)}\n{boxes}".lower().count(file.name.lower())


def _shown_beside(frame: Frame, upload: str, file: Path) -> bool:
    """Whether the part of the form with this file box, and no other question, shows the name of the file."""
    look = """(el, file) => {
      let box = el;
      while (box.parentElement && [...box.parentElement.querySelectorAll("[data-agent]")].every((other) => other === el)) box = box.parentElement;
      return (box.innerText || "").toLowerCase().includes(file.toLowerCase());
    }"""
    control = _control(frame, upload)
    return control.count() == 1 and bool(control.evaluate(look, file.name))


def _words_on(frame: Frame) -> str:
    return frame.evaluate("() => document.body.innerText")


def _holds_file(frame: Frame, name: str) -> bool:
    """A plain file box shows its file itself. A hidden one belongs to a script, which has to show the file."""
    seen = "(e) => e.files.length > 0 && e.getClientRects().length > 0 && e.offsetWidth > 20 && getComputedStyle(e).opacity !== '0'"
    control = _control(frame, name)
    return control.count() == 1 and bool(control.evaluate(seen))


def _is_asked(field: _Field) -> bool:
    return field.kind not in ("file", "password") and bool(field.label) and not field.adds


def _is_kept(field: _Field) -> bool:
    """A box to tick is not, because it often means that you agree. You tick it again yourself."""
    return field.kind not in ("file", "password", "checkbox") and not is_one_time(field.label)


def _typed_before(field: _Field, fields: list[_Field], typed: dict[str, str]) -> str | None:
    """Found by its words if the page has given the question another name since."""
    if field.key in typed or sum(other.label == field.label for other in fields) != 1:
        return typed.get(field.key)
    same = [value for key, value in typed.items() if key.rpartition("|")[0] == field.label]
    return same[0] if len(same) == 1 else None


def _remember(field: _Field, fields: list[_Field], typed: dict[str, str]) -> None:
    if sum(other.label == field.label for other in fields) == 1:
        for key in [key for key in typed if key.rpartition("|")[0] == field.label]:
            del typed[key]
    typed[field.key] = field.value


def _name(field: _Field) -> str:
    return field.label or "A question without a name"


def _says_same(field: _Field, answer: str) -> bool:
    """ "Jaipur, Rajasthan, India" for "Jaipur", or a phone number or link written in another way."""
    if not field.answered or field.kind in ("yesno", "checkbox"):
        return False
    value, wanted = (re.sub(r"^(?:https? )?(?:www )?", "", plain(each)) for each in (field.value, answer))
    digits, wanted_digits = (re.sub(r"\D", "", each) for each in (field.value, answer))
    if len(wanted_digits) >= 10 and not re.search(r"[a-z]", wanted):
        return digits[-10:] == wanted_digits[-10:]
    return value == wanted or plain(field.value.split(",")[0]) == wanted or (field.kind != "text" and value.startswith(f"{wanted} "))


def _for_you(note: str, left: list[_Field], has_bot_check: bool = False) -> Outcome:
    options = {field.label: field.question.options for field in left if field.question.options}
    questions, long = list(dict.fromkeys(map(_name, left))), [field.label for field in left if field.long]
    return Outcome(note=note, questions=questions, options=options, long=long, has_bot_check=has_bot_check)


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
    for look in range(int(LOOK_FOR_FORM_SECONDS * 2)):
        for frame in page.frames:
            fields = [] if _BOT_CHECK.search(frame.url) else _read(frame)
            if any(field.kind == "password" for field in fields) or _resume_field(fields):
                return frame
        if look % 4 == 1:  # Not at once, because a page that is still starting can miss it.
            with suppress(BrowserError):
                button = page.get_by_role("button", name=_SHOW_FORM)
                if button.count():
                    button.first.click(timeout=2000)
        page.wait_for_timeout(500)
    return None


_SHOW_FORM = re.compile(r"^\s*i['’]?m interested\s*$", re.IGNORECASE)  # Zoho Recruit opens its form after this.


_SCHOOL_PART = re.compile(r"(?:school|university|college|degree|discipline|major|field of study)\b", re.IGNORECASE)
_JOB_PART = re.compile(r"(?:company|employer|job title|title|role|position)\b", re.IGNORECASE)
_ONLY_A_DATE = re.compile(r"(?:start|end) (?:date )?(?:month|year|date)", re.IGNORECASE)


def _number_copies(fields: list[_Field]) -> list[_Field]:
    seen = Counter()
    for field in fields:
        field.copy_no = seen[field.label, field.name]
        seen[field.label, field.name] += 1
    return fields


def _say_of_what(fields: list[_Field]) -> list[_Field]:
    """ "Start date year" alone does not say of what. The questions just before it do."""
    part = ""
    for field in fields:
        if _ONLY_A_DATE.fullmatch(field.label):
            field.label = f"{part}: {field.label}" if part else field.label
        else:
            part = "Education" if _SCHOOL_PART.match(field.label) else "Job" if _JOB_PART.match(field.label) else ""
    return fields


def _read(frame: Frame) -> list[_Field]:
    try:
        return _number_copies(_say_of_what([_Field(**field) for field in frame.evaluate(_READ_FORM)]))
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
            return _choose_from_list(frame, control, value, field.options)
        if field.kind == "checkbox":
            if value.lower() == "yes":
                control.check(timeout=3000, force=True)
            return value.lower() in ("yes", "no")
        if field.kind == "yesno":
            if value.lower() in ("yes", "no"):
                _control(frame, f"{field.id}-{value.lower()}").click(timeout=3000)
            return value.lower() in ("yes", "no")
        positions = _positions(field.options, value)
        for position in positions:
            if field.kind == "select":
                control.select_option(index=position, timeout=3000)
            else:
                _control(frame, f"{field.id}-{position}").check(timeout=3000, force=True)
        return bool(positions)
    except BrowserError:
        if frame.page.is_closed():
            raise
        return False


def _positions(options: list[str], value: str) -> list[int]:
    """Where the answer is. Several boxes that you ticked are kept as one answer, in the order of the form."""
    for i, name in enumerate(options):
        if name.lower() == value.lower():
            return [i]
    found, rest = [], value
    for i, name in enumerate(options):
        if name and f"{rest}, ".startswith(f"{name}, "):
            found.append(i)
            rest = rest[len(name) + 2 :]
    return [] if rest else found


def _open_list(frame: Frame, field: _Field) -> list[str]:
    """The choices of a list drawn by a script. None are shown for one that is searched by typing."""
    control = _control(frame, field.id)
    try:
        control.click(timeout=3000)
        names: list[str] = []
        for _ in range(6):  # Some lists are looked up online.
            frame.page.wait_for_timeout(300)
            names = [" ".join(name.split()) for name in frame.locator(_SHOWN_OPTIONS).all_inner_texts()]
            if any(not _NO_OPTIONS.match(name) for name in names):
                break
        control.press("Escape", timeout=3000)
    except BrowserError:
        if frame.page.is_closed():
            raise
        return []
    return [name for name in names if not _NO_OPTIONS.match(name)]


def _choose_from_list(frame: Frame, control, value: str, known: list[str]) -> bool:
    if value not in known and control.evaluate("(e) => e.tagName !== 'INPUT'"):  # Nothing can be typed in this list.
        return False
    control.click(timeout=3000)
    if value not in known:
        control.fill(value, timeout=3000)
    options = frame.locator(_SHOWN_OPTIONS)
    for _ in range(int(SEARCH_LIST_SECONDS * 4)):  # Some lists are looked up online.
        frame.page.wait_for_timeout(250)
        names = [" ".join(name.split()).lower() for name in options.all_inner_texts()]
        for i, name in enumerate(names):
            if plain(name) == plain(value) or (value not in known and re.match(rf"{re.escape(value.lower())}\s*[,+(]", name)):
                options.nth(i).click(timeout=3000)
                return True
    if value not in known:
        control.fill("", timeout=3000)
    control.press("Escape")
    return False


_SHOWN_OPTIONS = '[role="option"]:visible'
_NO_OPTIONS = re.compile(r"-none-|no (?:options|results|matches)|loading|type to|start typing", re.IGNORECASE)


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


def _wait_for_confirmation(
    page: Page, already_said: int, stop: threading.Event, seconds: float, watch: Callable[[], bool] = lambda: False
) -> bool:
    """`watch` looks at the form while you work on it. The time starts again each time you change something."""
    ends = time.monotonic() + seconds
    while time.monotonic() < ends and not stop.is_set():
        if page.is_closed():
            return False
        # Words that were already on the page before confirm nothing.
        if _CONFIRMED_PAGE.search(urlsplit(page.url).path) or _confirmations(page) > already_said:
            return True
        if watch():
            ends = time.monotonic() + seconds
        page.wait_for_timeout(500)
    return False
