"""Domain and name normalization used to deduplicate companies."""

import pytest

from app.common.normalize import normalize_name, site_domain


def test_same_company_written_differently() -> None:
    assert normalize_name("Example B.V.") == normalize_name("example bv") == "example"
    assert normalize_name("EXAMPLE") == "example"
    assert normalize_name("Rossi S.r.l.") == normalize_name("ROSSI srl") == "rossi"
    assert normalize_name("Müller & Söhne GmbH") == "muller sohne"
    assert normalize_name("Café   Crème, Inc.") == "cafe creme"


def test_legal_forms_only_kept() -> None:
    assert normalize_name("AG") == "ag"
    assert normalize_name("S.p.A.") == "spa"
    assert normalize_name("Ltd Inc") == "ltd inc"
    assert normalize_name("") == ""


def test_only_trailing_legal_forms_are_dropped() -> None:
    assert normalize_name("AB Initio") == "ab initio"
    assert normalize_name("Ag Solutions") == "ag solutions"
    assert normalize_name("Foo Bar GmbH Inc") == "foo bar"


def test_www_kept_when_nothing_else_remains() -> None:
    assert site_domain("https://www.com/") == "www.com"


def test_legal_form_inside_a_word_is_kept() -> None:
    assert normalize_name("Sasol Abbott") == "sasol abbott"


@pytest.mark.parametrize(
    ("url", "domain"),
    [
        ("https://www.Example.COM/path?q=1", "example.com"),
        ("http://example.com:8080/", "example.com"),
        ("https://shop.example.com", "shop.example.com"),
        ("https://www.example.com.", "example.com"),
        ("", ""),
        ("example.com", ""),
        ("ftp://example.com", ""),
        ("https://user:pw@example.com/", ""),
        ("javascript:alert(1)", ""),
    ],
)
def test_site_domain(url: str, domain: str) -> None:
    assert site_domain(url) == domain
