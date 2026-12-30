"""Job collection against fake servers. No network."""

import html
import os
import time

import httpx2
import pytest

from roleradar.intake import clean_url
from roleradar.llm import MockLLM
from roleradar.models import Preferences, SourcesConfig, WorkMode
from roleradar.places import place_rank
from roleradar.sources import collect_jobs
from roleradar.sources.boards import ashby_url, greenhouse_url, html_to_text
from roleradar.sources.http import JobClient, SourceError

BODY = "<h2>Requirements</h2><ul><li><p>5+ years of experience</p></li><li>Python &amp; Docker</li></ul>"
IP_TAG = "Please mention the word **PLUM** and tag RMTIzLjQ1LjY3Ljg5 when applying (#RMTIzLjQ1LjY3Ljg5). Thanks."

REPLIES = {
    "www.arbeitnow.com": {
        "data": [
            {"url": "https://www.arbeitnow.com/jobs/1", "title": "Backend Engineer", "company_name": "Tarn GmbH",
             "location": "Berlin", "remote": False, "description": BODY},
        ]
    },
    "remoteok.com": [
        {"legal": "Please link back"},
        {"url": "https://remoteOK.com/remote-jobs/2", "position": "Backend Engineer", "company": "Fennel",
         "location": "Asia", "salary_min": 40000, "salary_max": 70000,
         "description": f"<p>We\u00e2\u0080\u0099re hiring</p>{BODY}<br/>{IP_TAG}"},
    ],
    "boards-api.greenhouse.io": {
        "jobs": [
            {"absolute_url": "https://job-boards.greenhouse.io/tarn/jobs/3", "title": "Data Engineer",
             "location": {"name": "Remote, India"}, "application_deadline": "2030-08-01T20:00:00Z",
             "content": html.escape(BODY)},
        ]
    },
    "api.lever.co": [
        {"hostedUrl": "https://jobs.lever.co/moss/4", "text": "Backend Engineer", "workplaceType": "hybrid",
         "categories": {"location": "Pune", "allLocations": ["Pune", "Delhi"]}, "descriptionPlain": "About us",
         "lists": [{"text": "Requirements:", "content": "<li>Python</li>"}],
         "salaryRange": {"min": 85000, "max": 175000, "currency": "USD", "interval": "per-year-salary"}},
    ],
    "api.ashbyhq.com": {
        "jobs": [
            {"jobUrl": "https://jobs.ashbyhq.com/reed/5", "title": "Backend Engineer", "location": "Oslo",
             "workplaceType": "OnSite", "descriptionHtml": BODY, "isListed": True,
             "compensation": {"summaryComponents": [{"compensationType": "Salary", "interval": "1 YEAR",
                              "currencyCode": "EUR", "minValue": 60000, "maxValue": None}]}},
            {"jobUrl": "https://jobs.ashbyhq.com/reed/6", "title": "Secret", "isListed": False},
        ]
    },
}  # fmt: skip

ALL = SourcesConfig(
    arbeitnow=True, remoteok=True, greenhouse={"Tarn": "tarn"}, lever={"Moss": "moss"}, ashby={"Reed": "reed"}
)


@pytest.fixture
def server():
    """A fake internet. Set replies[host] to a list to answer with one item per call."""

    class Server:
        replies = {host: httpx2.Response(200, json=data) for host, data in REPLIES.items()}
        requests: list[httpx2.Request] = []
        waits: list[float] = []

        def handle(self, request):
            self.requests.append(request)
            reply = self.replies[request.url.host]
            if isinstance(reply, list):
                reply = reply.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        def client(self):
            return JobClient(httpx2.MockTransport(self.handle), self.waits.append)

    server = Server()
    server.replies, server.requests, server.waits = dict(server.replies), [], []
    return server


@pytest.fixture
def collect(server, tmp_path):
    return lambda config=ALL: collect_jobs(config, tmp_path / "cache", client=server.client())


def test_every_source_becomes_a_job_with_its_source_and_link(collect):
    result = collect()
    assert result.problems == []
    assert [(job.source, job.company) for job in result.jobs] == [
        ("Greenhouse", "Tarn"), ("Lever", "Moss"), ("Ashby", "Reed"), ("Arbeitnow", "Tarn GmbH"), ("Remote OK", "Fennel"),
    ]  # fmt: skip
    assert all(job.url.startswith("https://") for job in result.jobs)


def test_collected_text_is_understood_by_extraction(collect):
    lever = next(job for job in collect().jobs if job.source == "Lever")
    details = MockLLM().extract_job(lever.text)
    assert (details.title, details.company, details.location) == ("Backend Engineer", "Moss", "Pune; Delhi")
    assert (details.work_mode, details.salary_max, details.salary_period) == (WorkMode.HYBRID, 175000, "year")
    assert details.requirements[0].any_of == ["Python"]


def test_unstated_facts_are_left_out(collect):
    jobs = {job.source: job.text for job in collect().jobs}
    assert "Remote" not in jobs["Arbeitnow"] and "Onsite" not in jobs["Arbeitnow"]  # remote=False is ambiguous
    assert "70000" not in jobs["Remote OK"]  # the currency is not stated
    assert "Salary: EUR 60000 per year" in jobs["Ashby"]
    assert "Apply by: 2030-08-01" in jobs["Greenhouse"]


def test_remote_ok_ip_address_tag_is_never_stored(collect, tmp_path):
    job = next(job for job in collect().jobs if job.source == "Remote OK")
    stored = "".join(path.read_text() for path in (tmp_path / "cache").iterdir())
    assert "We’re hiring" in job.text and "Python & Docker" in job.text
    assert "RMTIz" not in job.text and "RMTIz" not in stored and "PLUM" not in stored


def test_requests_do_not_identify_the_user(collect, server):
    collect()
    for request in server.requests:
        sent = f"{request.url} {request.headers}".lower()
        assert request.method == "GET"
        assert not any(word in sent for word in ("roleradar", "@", "cookie", "authorization"))


def test_results_are_reused_until_the_cache_expires(collect, server, tmp_path):
    import os

    first = collect()
    assert collect() == first
    assert len(server.requests) == 5
    for path in (tmp_path / "cache").iterdir():
        os.utime(path, (0, 0))
    collect()
    assert len(server.requests) == 10


def test_a_damaged_cache_is_ignored(collect, server, tmp_path):
    collect()
    for path in (tmp_path / "cache").iterdir():
        path.write_text("{broken")
    assert len(collect().jobs) == 5


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (httpx2.Response(404), "no such board"),
        (httpx2.Response(403), "refused"),
        (httpx2.Response(302, headers={"Location": "http://localhost/"}), "refused"),
        (httpx2.Response(503), "having problems (HTTP 503). Tried 3 times"),
        (httpx2.Response(429, headers={"Retry-After": "900"}), "wait of 900 seconds"),
        (httpx2.ReadTimeout("slow"), "too long to answer. Tried 3 times"),
        (httpx2.ConnectError("offline"), "could not be reached"),
        (httpx2.Response(200, text="<html>"), "not valid JSON"),
        (httpx2.Response(200, json={"surprise": 1}), "expected format"),
        (httpx2.Response(200, json=[]), "expected format"),
        (httpx2.Response(200, json={"jobs": []}), "no jobs right now"),
    ],
)
def test_a_failing_source_is_explained_and_the_rest_still_work(collect, server, reply, message):
    server.replies["boards-api.greenhouse.io"] = reply
    result = collect()
    assert len(result.jobs) == 4
    assert len(result.problems) == 1
    assert "Greenhouse (Tarn)" in result.problems[0] and message in result.problems[0]


def test_a_short_outage_is_retried_with_growing_waits(collect, server):
    good = httpx2.Response(200, json=REPLIES["remoteok.com"])
    busy = httpx2.Response(429, headers={"Retry-After": "7"})
    server.replies["remoteok.com"] = [httpx2.Response(500), busy, good]
    assert len(collect(SourcesConfig(remoteok=True)).jobs) == 1
    assert server.waits == [1, 7]


def make_older(cache, hours):
    for file in cache.glob("*.json"):
        os.utime(file, (time.time() - hours * 3600,) * 2)


def test_an_hourly_check_asks_only_for_what_changed(ask, server, tmp_path):
    board, config = "boards-api.greenhouse.io", SourcesConfig(greenhouse={"Tarn": "tarn"})
    server.replies[board] = httpx2.Response(200, json=REPLIES[board], headers={"ETag": '"v1"'})
    first = ask(config).jobs
    assert ask(config).jobs == first and len(server.requests) == 1  # Asked a moment ago.
    make_older(tmp_path / "cache", hours=1)
    server.replies[board] = httpx2.Response(304)
    result = ask(config)
    assert (result.jobs, result.problems) == (first, [])
    assert server.requests[-1].headers["If-None-Match"] == '"v1"' and len(server.requests) == 2
    assert ask(config).jobs == first and len(server.requests) == 2  # "Not changed" counts as an answer.
    make_older(tmp_path / "cache", hours=1)
    server.replies[board] = httpx2.Response(200, json={"jobs": REPLIES[board]["jobs"] * 2})
    assert len(ask(config).jobs) == 2
    make_older(tmp_path / "cache", hours=1)
    ask(config)
    assert "If-None-Match" not in server.requests[-1].headers  # The last reply had no version.


def test_adzuna_is_asked_less_often_because_its_key_is_limited(ask, server, monkeypatch, tmp_path):
    monkeypatch.setenv("ROLERADAR_ADZUNA_APP_ID", "my-id")
    monkeypatch.setenv("ROLERADAR_ADZUNA_KEY", "my-key")
    server.replies["api.adzuna.com"] = httpx2.Response(200, json={"results": [ADZUNA_JOB]})
    ask(SourcesConfig())
    once = len(server.requests)  # One for each job title.
    for hours, asked in ((3, once), (7, 2 * once)):
        make_older(tmp_path / "cache", hours)
        ask(SourcesConfig())
        assert len(server.requests) == asked


def test_requests_to_one_host_are_spaced_out(collect, server):
    collect(SourcesConfig(lever={"A": "a", "B": "b", "C": "c"}))
    assert server.waits == [1, 1]


def test_board_names_cannot_change_the_address():
    assert greenhouse_url("../../evil?x=1").startswith("https://boards-api.greenhouse.io/v1/boards/..%2F..%2Fevil%3Fx")
    assert "evil.example" not in httpx2.URL(ashby_url("@evil.example/")).host


def test_html_keeps_structure_and_drops_scripts():
    assert html_to_text(f"<script>steal()</script>{BODY}<p>a<br>b</p>").splitlines() == [
        "Requirements:", "- 5+ years of experience", "- Python & Docker", "a", "b",
    ]  # fmt: skip


def test_oversized_reply_is_refused(server, monkeypatch):
    monkeypatch.setattr("roleradar.sources.http.MAX_BYTES", 10)
    with pytest.raises(SourceError, match="too large"):
        server.client().get_json("https://remoteok.com/api")


def test_html_pasted_inside_html_is_also_cleaned():
    mixed = f"<ul><li>First</li></ul>{html.escape(BODY)}"
    assert html_to_text(mixed).splitlines() == ["- First", "Requirements:", "- 5+ years of experience", "- Python & Docker"]


# ---------- Sources that are searched by title ----------

WANTED = Preferences(titles=["Cloud Engineer"], locations=["Pune"], years=3.4)
HIMALAYAS_JOB = {
    "title": "DevOps Engineer", "companyName": "Tarn", "locationRestrictions": ["Brazil", "Kenya", "Peru", "India"],
    "applicationLink": "https://himalayas.app/companies/tarn/jobs/devops?utm_source=api", "description": BODY,
    "minSalary": 1200000, "maxSalary": 1800000, "currency": "INR", "salaryPeriod": "annual",
    "pubDate": "1797449532", "expiryDate": 1799940584,
}  # fmt: skip
ADZUNA_JOB = {
    "title": "<strong>Cloud</strong> Engineer", "company": {"display_name": "Moss"}, "location": {"display_name": "Pune, Maharashtra"},
    "redirect_url": "https://www.adzuna.in/land/ad/1?se=a&utm_medium=api", "description": "Run our AWS…",
    "created": "2026-12-20T08:00:00Z", "salary_min": 900000, "salary_max": 900000, "salary_is_predicted": "1",
}  # fmt: skip


@pytest.fixture
def ask(server, tmp_path):
    def ask(config, wanted=WANTED):
        return collect_jobs(config, tmp_path / "cache", wanted, server.client())

    return ask


def test_himalayas_is_asked_for_your_titles_in_your_country(ask, server):
    server.replies["himalayas.app"] = httpx2.Response(200, json={"jobs": [HIMALAYAS_JOB]})
    job = ask(SourcesConfig(himalayas=True)).jobs[0]
    assert (job.title, job.company, job.place) == ("DevOps Engineer", "Tarn", "India and 3 other countries (Remote)")
    assert "Salary: INR 1200000 - 1800000 per year" in job.text and "- Python & Docker" in job.text
    assert (str(job.posted_on), str(job.closes_on)) == ("2026-12-16", "2027-01-14")
    assert clean_url(job.url) == HIMALAYAS_JOB["applicationLink"]  # Its terms ask for the link unchanged.
    sent = server.requests[0].url.params
    assert (sent["q"], sent["country"], sent["seniority"]) == ("Cloud Engineer", "IN", "Entry-level,Mid-level")


def test_jobicy_is_asked_for_remote_jobs_open_to_your_region(ask, server):
    job = {
        "url": "https://jobicy.com/jobs/1-cloud-engineer", "jobTitle": "Cloud &amp; DevOps Engineer", "companyName": "Tarn",
        "jobGeo": "APAC,  EMEA,  USA", "jobDescription": BODY, "pubDate": "2026-12-28T08:15:36+00:00",
        "expiryDate": "2027-01-27T23:59:59+00:00", "salaryMin": 80000, "salaryMax": 100000, "salaryCurrency": "AUD",
        "salaryPeriod": "yearly",
    }  # fmt: skip
    server.replies["jobicy.com"] = httpx2.Response(200, json={"jobs": [job, job | {"url": "https://jobicy.com/jobs/2", "jobGeo": "USA"}]})
    first, second = ask(SourcesConfig(jobicy=True)).jobs[:2]  # The same for each title searched.
    assert (first.title, first.source, first.url) == ("Cloud & DevOps Engineer", "Jobicy", job["url"])
    assert "Salary: AUD 80000 - 100000 per year" in first.text and "- Python & Docker" in first.text
    assert (str(first.posted_on), str(first.closes_on)) == ("2026-12-28", "2027-01-27")
    assert (place_rank(first.place, ["Mumbai"]), place_rank(second.place, ["Mumbai"])) == (1, None)
    sent = server.requests[0].url.params
    assert (sent["tag"], sent["geo"]) == ("Cloud Engineer", "apac")


def test_a_search_that_finds_nothing_is_not_a_problem(ask, server):
    server.replies["himalayas.app"] = httpx2.Response(200, json={"jobs": []})
    assert ask(SourcesConfig(himalayas=True)).problems == []


def test_adzuna_needs_your_key_and_never_stores_it(ask, server, monkeypatch, tmp_path):
    server.replies["api.adzuna.com"] = httpx2.Response(200, json={"results": [ADZUNA_JOB]})
    assert ask(SourcesConfig()).jobs == [] and server.requests == []
    monkeypatch.setenv("ROLERADAR_ADZUNA_APP_ID", "my-id")
    monkeypatch.setenv("ROLERADAR_ADZUNA_KEY", "my-key")
    assert ask(SourcesConfig(), Preferences(titles=["Cloud Engineer"], locations=["Oslo"])).jobs == []  # India only.
    job = ask(SourcesConfig()).jobs[0]
    assert (job.title, job.company, job.place, job.partial) == ("Cloud Engineer", "Moss", "Pune, Maharashtra", True)
    assert "Salary" not in job.text  # Only Adzuna's guess.
    assert server.requests[0].url.params["app_key"] == "my-key"
    files = list((tmp_path / "cache").iterdir())
    assert files and not any("my-key" in file.name or "my-key" in file.read_text() for file in files)


def test_a_refused_key_is_explained_without_showing_it(ask, server, monkeypatch):
    monkeypatch.setenv("ROLERADAR_ADZUNA_APP_ID", "my-id")
    monkeypatch.setenv("ROLERADAR_ADZUNA_KEY", "my-key")
    server.replies["api.adzuna.com"] = httpx2.Response(401)
    problems = ask(SourcesConfig()).problems
    assert "refused the request" in problems[0] and "my-key" not in str(problems)
