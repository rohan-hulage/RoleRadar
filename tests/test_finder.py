"""Finding the job lists of companies, against fake servers. No network."""

from datetime import date, timedelta

import httpx2
import pytest

from roleradar.models import RawJob
from roleradar.sources.finder import (
    Board,
    Companies,
    all_sources,
    board_names,
    companies_in,
    look_up,
    same_company,
)
from roleradar.sources.http import JobClient
from roleradar.storage import connect

TODAY = date(2026, 12, 28)
NOT_FOUND = httpx2.Response(404)


def greenhouse(name, *places):
    jobs = [{"absolute_url": f"https://x.example/{i}", "title": "Engineer", "location": {"name": place}, "content": ""} for i, place in enumerate(places)]
    return {f"/v1/boards/{name}": {"name": name.title()}, f"/v1/boards/{name}/jobs": {"jobs": jobs}}


def lever(name, text, place):
    job = {"hostedUrl": "https://jobs.lever.co/x/1", "text": "Engineer", "categories": {"location": place}, "descriptionPlain": text}
    return {f"/v0/postings/{name}": [job]}


@pytest.fixture
def find():
    """Looks up companies on a pretended internet, where only these addresses exist."""

    def find(companies, pages, places=("Mumbai",), broken=(), stopping=lambda: False):
        def handle(request):
            if request.url.host in broken:
                raise httpx2.ConnectError("offline")
            data = pages.get(request.url.path)
            return NOT_FOUND if data is None else httpx2.Response(200, json=data)

        return look_up(companies, list(places), stopping, lambda: JobClient(httpx2.MockTransport(handle), lambda _: None))

    return find


def test_the_list_of_a_company_is_found_by_its_name(find):
    pages = greenhouse("tarn", "Mumbai, India", "Oslo") | lever("mossfern", "At Moss Fern we build things.", "Bengaluru")
    assert find(["Tarn Technologies Pvt Ltd", "Moss Fern", "Reed"], pages) == {
        "Tarn Technologies Pvt Ltd": Board(kind="greenhouse", name="tarn", jobs=2),
        "Moss Fern": Board(kind="lever", name="mossfern", jobs=1),
        "Reed": None,
    }


def test_a_list_is_not_used_if_it_may_belong_to_another_company(find):
    other = greenhouse("tarn", "Mumbai, India") | {"/v1/boards/tarn": {"name": "Tarn Hotels"}}
    assert find(["Tarn"], other) == {"Tarn": None}
    assert find(["Moss"], lever("moss", "At Reed we build things.", "Mumbai")) == {"Moss": None}


def test_a_list_without_jobs_in_your_country_is_not_a_source(find):
    pages = greenhouse("tarn", "Oslo", "Remote, US")
    assert find(["Tarn"], pages) == {"Tarn": None}
    assert find(["Tarn"], pages, places=["Oslo"])["Tarn"].jobs == 2


def test_a_company_is_tried_again_if_a_site_could_not_be_reached(find):
    assert find(["Tarn"], {}, broken=["api.lever.co"]) == {}
    assert find(["Tarn"], greenhouse("tarn", "Mumbai"), broken=["api.lever.co"])["Tarn"].kind == "greenhouse"


def test_nothing_is_saved_for_companies_left_when_the_app_stops(find):
    assert find(["Tarn"], greenhouse("tarn", "Mumbai"), stopping=lambda: True) == {}


def test_names_of_companies():
    assert board_names("Sigmoid Labs Pvt. Ltd.") == ["sigmoid", "sigmoidlabspvtltd"]
    assert board_names("Moss & Fern") == ["mossfern", "moss-fern"]
    assert same_company("Tarn India Private Limited", "Tarn, Inc.") and not same_company("Tarn", "Tarn Hotels")
    assert not same_company("India Solutions", "Global Services")  # Nothing in these names is their own.


def test_companies_are_remembered_and_looked_up_once_a_month(tmp_path):
    companies = Companies(connect(tmp_path / "jobs.db"))
    companies.meet(["Tarn", "tarn", "Moss", "Reed", "Razorpay", "The Company"])  # Razorpay's list is known already.
    assert companies.to_look_up(TODAY, 9) == ["Tarn", "Moss", "Reed"]
    board = Board(kind="lever", name="tarn", jobs=3)
    assert companies.save("Tarn", board, TODAY) and not companies.save("Tarn", board, TODAY)  # New only once.
    companies.save("Moss", None, TODAY)
    assert companies.to_look_up(TODAY, 9) == ["Reed"]
    assert companies.to_look_up(TODAY + timedelta(days=31), 2) == ["Reed", "Tarn"]
    companies.save("Reed", Board(kind="lever", name="paytm", jobs=3), TODAY)  # The same list as Paytm's.
    assert companies.found()["lever"] == {"Tarn": "tarn"}
    assert companies.looked_up() == 3


def test_sources_need_no_choice_from_you():
    abroad, india = all_sources(["Oslo"], {}), all_sources(["Mumbai"], {"lever": {"Tarn": "tarn"}})
    assert abroad.himalayas and abroad.jobicy and not abroad.greenhouse and not abroad.foundit
    assert india.greenhouse and india.foundit and india.lever["Tarn"] == "tarn" and "Paytm" in india.lever


def test_companies_come_from_alerts_and_from_general_boards_in_your_country():
    def job(company, source, place, partial=False):
        return RawJob(text="x", company=company, source=source, place=place, partial=partial)

    jobs = [job("A", "LinkedIn", None, True), job("B", "Himalayas", "India (Remote)"), job("C", "Arbeitnow", "Berlin"),
            job("D", "Lever", "Mumbai"), job(None, "Himalayas", "India")]  # fmt: skip
    assert companies_in(jobs, ["Mumbai"]) == {"A", "B"}
    assert companies_in(jobs, ["Oslo"]) == {"A", "B", "C"}
