"""Job alert emails and the Gmail connection. No network: Google's replies are pretended."""

import base64
import json
import stat
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from roleradar.config import ConfigError
from roleradar.mail import Gmail, read_alert, read_alerts
from roleradar.mail.alerts import is_genuine
from roleradar.mail.gmail import SCOPE, _inbox
from roleradar.sources import SourceError
from tests.conftest import ROOT

LINKEDIN = (ROOT / "samples/alerts/linkedin.eml").read_bytes()
NAUKRI = (ROOT / "samples/alerts/naukri.eml").read_bytes()
PASSED = b"Authentication-Results: mx.google.com; dkim=pass header.i=@linkedin.com; dmarc=pass header.from=linkedin.com\n"
LINK = "https://www.linkedin.com/comm/jobs/view/9000000009/"


def alert(body, sender="jobalerts-noreply@linkedin.com"):
    return f"From: {sender}\nContent-Type: text/html; charset=utf-8\n\n{body}".encode()


# ---------- Reading alerts ----------


def test_linkedin_alert_gives_title_company_and_place():
    jobs = read_alert(LINKEDIN)
    assert [(j.title, j.company, j.place) for j in jobs] == [
        ("Senior Backend Engineer", "Tidewhistle Labs", "Bengaluru, Karnataka, India (Hybrid)"),
        ("Python Developer", "Mossbridge Software", "Pune, Maharashtra, India (On-site)"),
        ("Pastry Chef", "Crumbfield Bakery", "Mumbai, Maharashtra, India (On-site)"),
    ]
    assert all(job.partial and job.source == "LinkedIn" for job in jobs)
    assert "recruiting" not in jobs[0].text and "Unsubscribe" not in jobs[-1].text


@pytest.mark.parametrize(
    ("header", "expected"), [("Date: Thu, 24 Dec 2026 09:30:00 +0530\n", "2026-12-24"), ("Date: soon\n", "None"), ("", "None")]
)
def test_an_alert_job_keeps_the_day_the_email_came(header, expected):
    [job] = read_alert(header.encode() + alert(f'<a href="{LINK}">Python Developer</a>'))
    assert (str(job.emailed_on), job.posted_on) == (expected, None)  # It was posted some time before that.


def test_naukri_alert_keeps_experience_pay_and_skills():
    first, second = read_alert(NAUKRI)
    assert (first.title, first.company, first.place) == ("Backend Engineer", "Fernlight Systems", "Bengaluru")
    assert first.text.endswith("4-7 Yrs\n25-35 Lacs PA\nPython, FastAPI, PostgreSQL, Kafka")
    assert (second.company, second.place) == ("Oakrill Tech", "Pune")


def test_naukri_alert_with_ratings_and_cut_off_names():
    def card(link, *lines):
        address = f"https://www.naukri.com/jd/job-listings-{link}?uid=SECRET"
        return "".join(f'<a href="{address}"><p>{line}</p></a>' for line in lines)

    body = card("aws-engineer-oakrill-technologies-pune-chennai-2-to-5-years-231125000001", "AWS Engineer", "Oakrill Tec...",
                "3.8", "Pune, Chen...")  # fmt: skip
    body += card("cloud-engineer-fernlight-hyderabad-1-to-3-years-231125000002", "Cloud Engineer", "Fernlight", "Hybrid - Hyderabad")
    first, second = read_alert(alert(body, "naukrialerts@naukri.com"))
    assert (first.title, first.company, first.place) == ("AWS Engineer", "Oakrill Tec...", "Pune, Chen...")
    assert (second.title, second.company, second.place) == ("Cloud Engineer", "Fernlight", "Hybrid - Hyderabad")
    assert first.url.startswith("https://www.naukri.com/job-listings-aws-engineer-") and "3.8" not in first.text


@pytest.mark.parametrize("message", [LINKEDIN, NAUKRI])
def test_personal_codes_in_links_are_never_kept(message):
    assert b"SECRET" in message
    for job in read_alert(message):
        assert "SECRET" not in job.model_dump_json() and "?" not in job.url


@pytest.mark.parametrize(
    "sender",
    [
        "jobalerts-noreply@linkedin.com.evil.example",
        "jobs@evil-naukri.com",
        '"jobalerts-noreply@linkedin.com" <x@evil.example>',
        "messages-noreply@linkedin.com",
        "jobs@cutshort.io.evil.example",
        "jobs@notindeed.com",
    ],
)
def test_other_senders_are_ignored(sender):
    assert read_alert(alert(f'<a href="{LINK}">Python Developer</a>', sender)) == []


def test_only_real_job_addresses_are_used():
    body = (
        '<a href="https://evil.example/jobs/view/9000000001">Fake</a><a href="javascript:alert(1)">Bad</a>'
        '<a href="https://notlinkedin.com/jobs/view/9000000001">Fake</a>'
        '<a href="https://track.example/?to=https%3A%2F%2Fwww.linkedin.com%2Fjobs%2Fview%2Fpython-dev-9000000009">Real</a>'
    )
    assert [(job.title, job.url) for job in read_alert(alert(body))] == [
        ("Real", "https://www.linkedin.com/jobs/view/9000000009")
    ]


def test_an_unclear_company_is_not_guessed():
    [job] = read_alert(alert(f'<a href="{LINK}">Python Developer</a><p>Great benefits</p>'))
    assert (job.company, job.place) == (None, None) and "Great benefits" in job.text


def test_unreadable_alerts_are_reported():
    advert = alert("<p>New look!</p>")
    found = read_alerts([LINKEDIN, advert, alert("<p>New look!</p>", "alerts@cutshort.io"), b"\xff\x00 not an email"])
    assert len(found.jobs) == 3 and len(found.problems) == 2  # LinkedIn's other email is not a problem.
    assert "1 emails from Cutshort" in found.problems[0] and "unknown sender" in found.problems[1]


@pytest.mark.parametrize(
    ("sender", "link", "source", "url"),
    [
        ("alert@indeed.com", "https://in.indeed.com/rc/clk/dl?jk=0123456789abcdef&tk=SECRET", "Indeed", "https://in.indeed.com/viewjob?jk=0123456789abcdef"),
        ("no-reply@jobalert.indeed.com", "https://cts.indeed.com/v3?u=x&jk=0123456789abcdef", "Indeed", "https://in.indeed.com/viewjob?jk=0123456789abcdef"),
        ("jobs@cutshort.io", "https://cutshort.io/job/DevOps-Engineer-Pune-Acme-zUN3WmWP?token=SECRET", "Cutshort", "https://cutshort.io/job/DevOps-Engineer-Pune-Acme-zUN3WmWP"),
        ("hello@instahyre.com", "https://www.instahyre.com/job-256635-cloud-engineer-at-acme-pune/?t=SECRET", "Instahyre", "https://www.instahyre.com/job-256635-cloud-engineer-at-acme-pune/"),
        ("a@alerts.foundit.in", "https://www.foundit.in/job/cloud-engineer-acme-pune-44141773?t=SECRET", "Foundit", "https://www.foundit.in/job/cloud-engineer-acme-pune-44141773"),
        ("a@hirist.tech", "https://www.hirist.tech/j/cloud-engineer-1664488?ref=SECRET", "Hirist", "https://www.hirist.tech/j/cloud-engineer-1664488"),
        ("a@wellfound.com", "https://wellfound.com/jobs/3131872-devops-engineer?t=SECRET", "Wellfound", "https://wellfound.com/jobs/3131872-devops-engineer"),
    ],
)  # fmt: skip
def test_alerts_from_other_indian_sites_give_jobs_with_clean_links(sender, link, source, url):
    [job] = read_alert(alert(f'<a href="{link}">Cloud Engineer</a><p>Acme · Pune</p>', sender))
    assert (job.source, job.url, job.title, job.company, job.place) == (source, url, "Cloud Engineer", "Acme", "Pune")


def test_a_single_job_from_indeed_is_read_without_its_tracking_link():
    body = (
        "<p>Hi Maya,</p><h2>AWS Engineer</h2><p>Oakrill Tech, Inc. · Remote</p><p>₹2,40,000 a month</p>"
        '<a href="https://cts.indeed.com/v3/SECRET">View job</a><p>This is a bad match</p><p>Job details:</p><p>Full-time</p>'
        "<p>Job description preview:</p><p>Terraform and AWS</p><p>View full job description</p>"
        "<p>Keep your profile up to date:</p><p>Minimum base pay</p>"
    )
    subject = "AWS Engineer @ Oakrill Tech, Inc."
    message = alert(body, "Indeed <donotreply@match.indeed.com>").replace(b"\n", f"\nSubject: {subject}\n".encode(), 1)
    [job] = read_alert(message)
    assert (job.source, job.title, job.company, job.place) == ("Indeed", "AWS Engineer", "Oakrill Tech, Inc.", "Remote")
    assert job.url == "https://in.indeed.com/jobs?q=AWS+Engineer+Oakrill+Tech%2C+Inc." and job.partial
    assert job.text.endswith("₹2,40,000 a month\nFull-time\nTerraform and AWS") and "SECRET" not in job.model_dump_json()


def test_a_confirmation_from_indeed_is_not_an_unreadable_alert():
    found = read_alerts([alert("<p>Application submitted</p>", "Indeed Apply <indeedapply@indeed.com>")])
    assert not found.jobs and not found.problems


@pytest.mark.parametrize(
    ("headers", "genuine"),
    [
        (PASSED, True),
        (b"", False),
        (b"Authentication-Results: mx.google.com; dmarc=fail\n" + PASSED, False),  # The second one is the sender's.
        (b"Authentication-Results: evil.example; dmarc=pass\n", False),
    ],
)
def test_forged_senders_are_caught(headers, genuine):
    assert is_genuine(headers + LINKEDIN) is genuine


# ---------- Gmail ----------


@pytest.fixture
def google(tmp_path, monkeypatch):
    monkeypatch.setenv("ROLERADAR_GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("ROLERADAR_GOOGLE_CLIENT_SECRET", "test-secret")
    return FakeGoogle(tmp_path)


class FakeGoogle:
    def __init__(self, folder):
        self.requests, self.token_reply = [], (200, {"access_token": "a", "refresh_token": "r", "scope": SCOPE})
        self.inbox = [PASSED + LINKEDIN, LINKEDIN]  # The second was not verified by Gmail.
        self.message_status = 200
        self.address = "maya@example.com"  # The account chosen on Google's page.
        self.gmail = Gmail(folder, httpx2.MockTransport(self.answer))
        self.token_file = folder / "gmail_token.json"

    def answer(self, request):
        self.requests.append(request)
        if request.url.path == "/token":
            return httpx2.Response(self.token_reply[0], json=self.token_reply[1])
        if request.url.path == "/revoke":
            return httpx2.Response(200)
        if request.url.path.endswith("/profile"):
            return httpx2.Response(self.message_status, json={"emailAddress": self.address})
        if request.url.path.endswith("/messages"):
            listed = {"messages": [{"id": str(i)} for i in range(len(self.inbox))]} if self.inbox else {}
            return httpx2.Response(self.message_status, json=listed)
        raw = base64.urlsafe_b64encode(self.inbox[int(request.url.path.split("/")[-1])]).rstrip(b"=").decode()
        return httpx2.Response(200, json={"raw": raw})

    def connect(self):
        query = parse_qs(urlsplit(self.gmail.sign_in_url("http://127.0.0.1:8000", "maya@example.com")).query)
        self.gmail.finish_sign_in(query["state"][0], "code")
        return query

    def times_opened(self):
        """How often the inbox was searched for news about applications, and for job alerts."""
        searched = [r.url.params.get("q", "") for r in self.requests if r.url.path.endswith("/messages")]
        news = sum("subject:application" in query for query in searched)
        return news, len(searched) - news


def test_sign_in_asks_for_read_only_access_and_keeps_the_token_private(google):
    query = google.connect()
    assert query["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert query["login_hint"] == ["maya@example.com"]
    assert google.gmail.connected and google.gmail.address == "maya@example.com"
    assert stat.S_IMODE(google.token_file.stat().st_mode) == 0o600
    assert json.loads(google.token_file.read_text()) == {"refresh_token": "r", "address": "maya@example.com"}


def test_only_the_inbox_you_were_asked_about_is_read(google):
    google.address = "someone.else@example.com"
    with pytest.raises(ConfigError, match="asked for maya@example.com. No email was read"):
        google.connect()
    assert not google.gmail.connected
    assert [r.url.path for r in google.requests] == ["/token", "/gmail/v1/users/me/profile", "/revoke"]


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("Maya.Rao@gmail.com", "mayarao+jobs@googlemail.com", True),
        ("Maya@example.com", "maya@example.com", True),
        ("maya.rao@example.com", "mayarao@example.com", False),  # Dots count outside Gmail.
        ("maya@gmail.com", "maya@example.com", False),
    ],
)
def test_other_spellings_of_the_same_inbox_are_known(one, other, same):
    assert (_inbox(one) == _inbox(other)) is same


def test_the_file_from_google_is_all_the_setup_needs(google, tmp_path, monkeypatch):
    monkeypatch.delenv("ROLERADAR_GOOGLE_CLIENT_SECRET")
    assert not google.gmail.configured
    for wrong in (b"hello", b"[]", b'{"web": {"client_id": "id", "client_secret": "s"}}', b'{"installed": {}}'):
        with pytest.raises(ConfigError, match="Desktop app"):
            google.gmail.save_client(wrong)
    google.gmail.save_client(b'{"installed": {"client_id": "from-file", "client_secret": "s", "project_id": "p"}}')
    assert stat.S_IMODE((tmp_path / "google_client.json").stat().st_mode) == 0o600
    assert google.connect()["client_id"] == ["from-file"]
    assert google.gmail.connected


def test_only_verified_alerts_are_returned_and_nothing_is_changed(google):
    google.connect()
    assert list(google.gmail.alerts(set())) == [("1", None), ("0", PASSED + LINKEDIN)]
    assert list(google.gmail.alerts({"0", "1"})) == []  # Each one is opened once.
    mail = [r for r in google.requests if r.url.host == "gmail.googleapis.com"]
    assert {r.method for r in mail} == {"GET"}
    query = mail[1].url.params["q"]  # After the check of which account it is.
    assert query.startswith("from:(jobalerts-noreply@linkedin.com OR naukri.com OR indeed.com") and "newer_than:14d" in query
    assert "-from:indeedapply@indeed.com" in query  # About an application, so not for this.


def test_application_emails_are_read_oldest_first_and_only_once(google):
    google.connect()
    google.inbox = [b"new", b"old", b"older"]
    assert list(google.gmail.updates({"1"})) == [("2", b"older"), ("0", b"new")]
    assert "category:promotions" in next(r for r in google.requests if r.url.path.endswith("/messages")).url.params["q"]


def test_an_empty_inbox_is_fine(google):
    google.connect()
    google.inbox = []
    assert list(google.gmail.alerts(set())) == []


def test_a_sign_in_that_was_not_started_here_is_refused(google):
    with pytest.raises(ConfigError, match="not started here"):
        google.gmail.finish_sign_in("made-up", "code")
    google.gmail.sign_in_url("http://127.0.0.1:8000", "maya@example.com")
    with pytest.raises(ConfigError, match="not started here"):
        google.gmail.finish_sign_in("wrong", "code")
    assert not google.gmail.connected and not google.requests


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        ((200, {"access_token": "a", "refresh_token": "r", "scope": "openid"}), "not allowed"),
        ((401, {"error": "invalid_client"}), "does not accept the file"),
        ((500, {}), "HTTP 500"),
    ],
)
def test_failed_sign_ins_are_explained(google, reply, message):
    google.token_reply = reply
    with pytest.raises(ConfigError, match=message):
        google.connect()
    assert not google.gmail.connected


def test_ended_access_and_gmail_errors_are_explained(google):
    google.connect()
    google.message_status = 403
    with pytest.raises(SourceError, match="Gmail API is turned on"):
        list(google.gmail.alerts(set()))
    google.token_reply = (400, {"error": "invalid_grant"})
    with pytest.raises(SourceError, match="Allow it again"):
        list(google.gmail.alerts(set()))
    assert not google.gmail.connected  # So the agent asks you again.


def test_disconnect_forgets_the_token_and_tells_google(google):
    google.connect()
    assert google.gmail.disconnect()
    assert not google.token_file.exists() and google.requests[-1].url.path == "/revoke"


def test_a_damaged_connection_can_be_removed(google):
    google.connect()
    google.token_file.write_text("{")
    assert google.gmail.disconnect() is False  # Google could not be told.
    assert not google.gmail.connected


def test_setup_is_needed_before_connecting(tmp_path, monkeypatch):
    monkeypatch.delenv("ROLERADAR_GOOGLE_CLIENT_ID", raising=False)
    with pytest.raises(ConfigError, match="one-time setup"):
        Gmail(tmp_path).sign_in_url("http://127.0.0.1:8000", "maya@example.com")
