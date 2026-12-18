import pytest

from app.common.sizes import (
    clean_employees,
    hint_outside_range,
    outside_range,
    parse_size_bands,
)
from app.companies.list_reader import find_website


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("25-500", [(25, 500)]),
        ("51-200", [(51, 200)]),
        ("5001+", [(5001, None)]),
        ("5,001+", [(5001, None)]),
        ("10.001+", [(10001, None)]),
        ("10001+", [(10001, None)]),
        ("51-200, 201-500", [(51, 200), (201, 500)]),
        ("201-500; 11-50", [(201, 500), (11, 50)]),
        ("11-50, 5,001+", [(11, 50), (5001, None)]),
        ("25 - 500 employees", [(25, 500)]),
        ("", []),
        ("big", []),
        ("500-25", []),
        ("many, 11-50", [(11, 50)]),
    ],
)
def test_parse_size_bands(text: str, expected: list[tuple[int, int | None]]) -> None:
    assert parse_size_bands(text) == expected


def test_a_drop_needs_every_band_to_disagree() -> None:
    gaps = [(11, 50), (5001, None)]  # two bands with a hole between them
    assert not outside_range(300, [(51, 200), (201, 500)])
    assert (
        outside_range(300, gaps) and not outside_range(20, gaps) and not outside_range(9000, gaps)
    )
    assert outside_range(5000, [(25, 500)]) and outside_range(601, [(25, 500)])
    assert not outside_range(600, [(25, 500)]) and not outside_range(20, [(25, 500)])
    assert outside_range(19, [(25, 500)]) and not outside_range(None, [(25, 500)])
    assert not outside_range(5000, []) and not outside_range(10**6, [(5001, None)])
    assert outside_range(100, [(5001, None)])


def test_size_hint_outside_every_band() -> None:
    bands = [(25, 500)]
    for hint in ("5001-10000", "10001+", "1000+", "5,001+"):
        assert hint_outside_range(hint, bands)
    for hint in ("unknown", "", "201-500", "10-49", "501-1000"):
        assert not hint_outside_range(hint, bands)
    assert not hint_outside_range("5001+", [(25, 500), (5001, None)])
    assert not hint_outside_range("1000+", [])


def test_clean_employees() -> None:
    assert clean_employees(250) == 250 and clean_employees(250.0) == 250
    for text, number in (
        ("5000", 5000),
        ("5,000", 5000),
        ("5.000", 5000),
        ("5000+", 5000),
        ("~5000", 5000),
        (" 12 ", 12),
    ):
        assert clean_employees(text) == number
    for bad in (True, False, 0, -4, 10**9, 12.5, None, "many", "12.5", "1-2", "", [5]):
        assert clean_employees(bad) is None


def test_find_website_rules() -> None:
    base = "https://list.example/m/acme"

    def page(*links: str) -> str:
        return "<body>" + "".join(links) + "</body>"

    one = page("<a href='https://www.acme-robotics.example/about'>Visit</a>")
    assert find_website(one, "Acme Robotics BV", base) == "https://www.acme-robotics.example/"
    anchor = page("<a href='https://zzz.example/x'>Website</a><a href='https://t.co/x'>t</a>")
    assert find_website(anchor, "Acme Robotics", base) == "https://zzz.example/"
    longer = page("<a href='https://zzz.example/x'>Visit our website now</a>")
    assert find_website(longer, "Acme Robotics", base) == ""
    ambiguous = page("<a href='https://a.example/'>Website</a><a href='https://b.example/'>Web</a>")
    assert find_website(ambiguous, "Acme Robotics", base) == ""
    social = page("<a href='https://facebook.com/acme'>Website</a><a href='/x'>site</a>")
    assert find_website(social, "Acme Robotics", base) == ""
    differ = page(
        "<a href='https://acme.example/'>link</a><a href='https://partner.example/'>Website</a>"
    )
    assert find_website(differ, "Acme Robotics", base) == ""
    same = page("<a href='https://acme.example/a'>link</a><a href='https://acme.example/'>Web</a>")
    assert find_website(same, "Acme Robotics", base) == "https://acme.example/"
    assert find_website(anchor, "Acme", base, excluded_hosts=["zzz.example"]) == ""


def test_domain_must_carry_the_name_not_just_start_like_it() -> None:
    base = "https://list.example/m/x"
    smart = "<a href='https://www.smartsheet.com/'>Smartsheet</a>"
    assert find_website(smart, "Smart Factory", base) == ""
    assert find_website(smart.replace("smartsheet", "smartfactory"), "Smart Factory", base) != ""
    tech = "<a href='https://www.techcrunch.com/a'>press</a>"
    assert find_website(tech, "Tech Solutions", base) == ""
    assert find_website(tech.replace("techcrunch", "tech-solutions"), "Tech Solutions", base)
    assert find_website("<a href='https://betatech.example/'>x</a>", "Beta BV", base)


def test_quality_aggregators_and_footer_links_are_ignored() -> None:
    base = "https://list.example/m/x"
    html = (
        "<a href='https://www.europages.com/acme'>Website</a>"
        "<footer><a href='https://sponsor.example/'>Website</a></footer>"
        "<a href='https://acme-gmbh.example/'>shop</a>"
    )
    hosts = ["europages.com"]
    assert (
        find_website(html, "Acme GmbH", base, excluded_hosts=hosts) == "https://acme-gmbh.example/"
    )
    assert find_website(html, "Acme GmbH", base) == ""  # europages "Website" disagrees
