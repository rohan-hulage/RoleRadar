from urllib.parse import parse_qs, urlsplit

import pytest

from roleradar.site_links import site_links, site_places


def links(title="Data Engineer", place="Chennai", years=4.6):
    return {link.site: link for link in site_links([title], [place], years)}


def searches(titles, places, **more):
    found = {}
    for link in site_links(titles, places, 4.6, **more):
        found.setdefault(link.site, []).append(link)
    return found


def query(link):
    return {key: values[0] for key, values in parse_qs(urlsplit(link.url).query).items()}


def test_each_site_gets_the_filters_it_takes():
    found = links(place="Mumbai")
    assert list(found) == ["Naukri", "LinkedIn", "Indeed", "Instahyre"]
    assert urlsplit(found["Naukri"].url).path == "/data-engineer-jobs-in-mumbai"
    assert query(found["Naukri"]) == {"k": "data engineer", "l": "mumbai", "experience": "5", "jobAge": "30", "sort": "f"}
    assert query(found["LinkedIn"]) == {"keywords": "Data Engineer in Mumbai", "f_TPR": "r604800", "sortBy": "DD"}
    assert query(found["Indeed"]) == {"q": "Data Engineer", "l": "Mumbai, Maharashtra", "sort": "date", "fromage": "14"}
    assert query(found["Instahyre"]) == {"skills": "Data Engineer", "location": "Mumbai", "years": "5"}
    assert found["Naukri"].filters == ["role", "place", "5 years of experience", "last 30 days", "newest first"]
    assert not any("experience" in text for site in ("LinkedIn", "Indeed") for text in found[site].filters)


def test_unknown_experience_is_left_out_and_none_is_not_unknown():
    assert not any("years" in link.url or "experience" in link.url for link in links(years=None).values())
    assert query(links(years=0)["Naukri"])["experience"] == "0"


def test_instahyre_gets_the_name_it_lists_for_bengaluru():
    assert query(links(place="Bengaluru")["Instahyre"])["location"] == "Bangalore"


TWO_BY_TWO = (["Data Engineer", "ML Engineer"], ["Chennai", "Mumbai"])


def test_three_sites_take_several_titles_and_cities_in_one_link():
    found = searches(*TWO_BY_TWO)
    [naukri], [linkedin], [instahyre] = found["Naukri"], found["LinkedIn"], found["Instahyre"]
    assert naukri.search == linkedin.search == instahyre.search == "2 roles in 2 places"
    assert urlsplit(naukri.url).path == "/data-engineer-ml-engineer-jobs-in-chennai"
    assert query(naukri) == {"k": "data engineer, ml engineer", "l": "chennai, mumbai", "experience": "5", "jobAge": "30", "sort": "f"}
    assert query(linkedin)["keywords"] == "Data Engineer or ML Engineer in Chennai or Mumbai"
    assert query(instahyre) == {"skills": "Data Engineer,ML Engineer", "location": "Chennai,Mumbai", "years": "5"}


def test_indeed_takes_several_titles_but_one_place():
    found = searches(*TWO_BY_TWO)["Indeed"]
    assert [link.search for link in found] == ["2 roles in Chennai", "2 roles in Mumbai"]
    assert [query(link)["l"] for link in found] == ["Chennai, Tamil Nadu", "Mumbai, Maharashtra"]
    assert {query(link)["q"] for link in found} == {"(Data Engineer) or (ML Engineer)"}


def test_three_or_more_are_listed_with_commas():
    [link] = searches(["A", "B", "C"], ["Chennai", "Mumbai", "Jaipur"])["LinkedIn"]
    assert query(link)["keywords"] == "A, B or C in Chennai, Mumbai or Jaipur"


def test_remote_is_a_filter_and_not_a_city():
    found = {site: [query(link) for link in links] for site, links in searches(["Data Engineer"], ["Remote"]).items()}
    assert found["Naukri"][0]["wfhType"] == "2" and "l" not in found["Naukri"][0]
    assert found["LinkedIn"][0]["f_WT"] == "2" and found["LinkedIn"][0]["keywords"] == "Data Engineer in India"
    assert found["Indeed"][0]["l"] == "Remote"
    assert found["Instahyre"][0]["location"] == "Work From Home"


def test_remote_does_not_narrow_the_search_in_your_cities():
    found = searches(["Data Engineer"], ["Chennai", "Remote"])
    for site in ("Naukri", "LinkedIn"):
        cities, remote = found[site]
        assert (cities.search, remote.search) == ("Data Engineer in Chennai", "Data Engineer, remote")
        assert not {"wfhType", "f_WT"} & set(query(cities))
    assert query(found["Instahyre"][0])["location"] == "Chennai,Work From Home"


def test_the_whole_of_india_is_not_tied_to_a_city():
    found = links(place="India")
    assert query(found["Naukri"])["l"] == "india" and query(found["Indeed"])["l"] == "India"
    assert query(found["LinkedIn"])["keywords"] == "Data Engineer in India"
    assert "location" not in query(found["Instahyre"])


def test_remote_jobs_abroad_are_only_on_linkedin():
    found = searches(["Data Engineer"], ["Remote"], in_country=False)
    assert list(found) == ["LinkedIn"] and query(found["LinkedIn"][0])["keywords"] == "Data Engineer"


def test_signs_in_a_title_do_not_make_two_titles():
    found = searches(["Engineer, Data", 'Lead (ML) "AI"'], ["Chennai"])
    assert query(found["Naukri"][0])["k"] == "engineer data, lead ml ai"
    assert query(found["Instahyre"][0])["skills"] == "Engineer Data,Lead ML AI"
    assert query(found["Indeed"][0])["q"] == "(Engineer Data) or (Lead ML AI)"


def test_nothing_chosen_gives_no_links():
    assert site_links([], ["Chennai"], None) == site_links(["Data Engineer"], [], None) == []


def test_the_places_to_choose_from():
    assert site_places(["Chennai", "Hydrabad"]) == ["Chennai", "Hyderabad", "Remote", "India"]
    assert site_places(["remote", "India", "Chennai"]) == ["Chennai", "Remote", "India"]
    assert site_places(["Berlin"]) == ["Berlin", "Remote"]


def test_a_city_abroad_gives_only_the_site_that_has_jobs_there():
    assert list(links(place="Berlin")) == ["LinkedIn"]


@pytest.mark.parametrize("title", ["C++ / C# Engineer", "AI & ML Engineer?x=1#top", "../../login", "https://bad.example/"])
def test_a_title_cannot_change_where_a_link_goes(title):
    found = links(title=title)
    hosts = {urlsplit(link.url).netloc for link in found.values()}
    assert hosts == {"www.naukri.com", "www.linkedin.com", "in.indeed.com", "www.instahyre.com"}
    assert query(found["Instahyre"])["skills"] == title and not urlsplit(found["Naukri"].url).fragment
