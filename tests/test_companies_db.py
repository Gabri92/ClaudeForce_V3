"""Companies in the database: deduplication, exclusions, contacts (no network)."""

import pytest

from app.common.models import CompanyStatus, Contact, FoundCompany, SourceLink, Zone
from app.db.manager import DatabaseManager
from app.db.queries import Queries

SRC = "https://directory.example/list"
TABLES = ("companies", "company_sources", "contacts", "status_history", "exclusions",
          "search_zones", "zones", "searches")  # fmt: skip


def _company(
    name: str = "Example B.V.",
    website: str = "https://www.example.nl/",
    city: str = "Eindhoven",
    source: str = SRC,
    country: str = "nl",
) -> FoundCompany:
    return FoundCompany(
        name=name, website=website, city=city, country=country, zone="Eindhoven", source_url=source
    )


@pytest.fixture
def ids(db: DatabaseManager) -> tuple[int, int]:
    """(search_id, zone_id) of a search with one zone."""
    db.add_manual_version({}, "user")
    search = db.create_search(1, "62", "50-249")
    (zone,) = db.save_proposed_zones(search, [Zone(name="Eindhoven", country="NL", reason="r",
                                                   sources=[SourceLink(url=SRC)])])  # fmt: skip
    return search, zone


def _counts(queries: Queries) -> dict[str, int]:
    return {t: queries.count(t) for t in TABLES}


def test_same_company_from_two_sources_is_one_row(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    """Contract test 6, by domain."""
    s, z = ids
    first = db.save_company(_company(), s, z)
    second = db.save_company(
        _company(name="EXAMPLE", website="http://example.nl:80/about", source="https://b.example/"),
        s,
        z,
    )
    assert first.created and first.visible and not second.created and second.visible
    assert first.id == second.id and queries.count("companies") == 1
    row = queries.company(first.id)
    assert row["sources"] == sorted([SRC, "https://b.example/"])  # type: ignore[index]
    assert row["status"] == "new" and row["country"] == "NL" and row["domain"] == "example.nl"  # type: ignore[index]


def test_same_company_from_two_zones_and_searches(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    s2 = db.create_search(1, "62", "50-249")
    (z2,) = db.save_proposed_zones(
        s2, [Zone(name="Delft", country="NL", reason="r", sources=[SourceLink(url=SRC)])]
    )
    a = db.save_company(_company(), s, z)
    b = db.save_company(_company(source="https://c.example/"), s2, z2)
    assert a.id == b.id and queries.count("companies") == 1
    row = queries.company(a.id)
    assert (row["search_id"], row["zone_id"]) == (s, z)  # type: ignore[index]
    assert queries.count("company_sources") == 2
    assert [c["id"] for c in queries.companies(search_id=s2)] == [a.id]


def test_same_company_by_name_when_no_domain(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    a = db.save_company(_company(website="", city=""), s, z)
    b = db.save_company(_company(name="example bv", website="", source="https://b.example/"), s, z)
    other_country = db.save_company(_company(website="", country="DE"), s, z)
    assert a.id == b.id != other_country.id and queries.count("companies") == 2
    # a later find with a domain completes the row without a duplicate
    c = db.save_company(_company(name="Example"), s, z)
    assert c.id == a.id and queries.count("companies") == 2
    row = queries.company(a.id)
    assert row["website"] == "https://www.example.nl/" and row["city"] == "Eindhoven"  # type: ignore[index]
    assert row["domain"] == "example.nl"  # type: ignore[index]
    # ... and the domain is now the key
    d = db.save_company(_company(name="Other name"), s, z)
    assert d.id == a.id


def test_same_name_different_domains_are_different_companies(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    a = db.save_company(_company(), s, z)
    b = db.save_company(_company(website="https://example.de/"), s, z)
    assert a.id != b.id and queries.count("companies") == 2


def test_fill_only_empty_fields(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    a = db.save_company(_company(city=""), s, z)
    db.save_company(_company(city="Delft", website="https://example.nl/other"), s, z)
    db.save_company(_company(city="Utrecht"), s, z)
    row = queries.company(a.id)
    assert row["city"] == "Delft" and row["website"] == "https://www.example.nl/"  # type: ignore[index]


def test_company_without_valid_source_link_is_refused(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    """Contract test 19, company half."""
    s, z = ids
    before = _counts(queries)
    for bad in ("", "javascript:alert(1)", "ftp://x.example", "https://u:p@x.example/"):
        with pytest.raises(ValueError, match="company without a valid source link"):
            db.save_company(_company(source=bad), s, z)
    assert _counts(queries) == before


def test_archived_and_excluded_companies_are_not_new(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    """Contract test 12: reappearing archived or excluded companies are not proposed again."""
    s, z = ids
    a = db.save_company(_company(), s, z)
    b = db.save_company(_company(name="Beta", website="https://beta.example/"), s, z)
    db.set_company_status(a.id, CompanyStatus.ARCHIVED)
    db.set_company_status(b.id, CompanyStatus.EXCLUDED)
    for name, site in (("Example", "https://example.nl"), ("Beta", "https://beta.example")):
        again = db.save_company(
            _company(name=name, website=site, source="https://z.example/"), s, z
        )
        assert not again.created and not again.visible and again.id in (a.id, b.id)
    assert queries.count("companies") == 2
    assert queries.company(a.id)["status"] == "archived"  # type: ignore[index]
    assert "https://z.example/" in queries.company(a.id)["sources"]  # type: ignore[index]
    # a company in another status is still to be processed
    db.set_company_status(a.id, CompanyStatus.TO_EVALUATE)
    assert db.save_company(_company(), s, z).visible
    db.set_company_status(a.id, CompanyStatus.CONTACTED)  # never re-processed
    assert not db.save_company(_company(), s, z).visible


def test_excluded_domain_creates_no_row(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    db._write("INSERT INTO exclusions (domain, reason, at) VALUES (?, '', ?)", ("bad.example", "t"))
    assert queries.is_excluded_domain("bad.example") and not queries.is_excluded_domain("x.example")
    before = _counts(queries)
    result = db.save_company(_company(name="Bad", website="https://www.bad.example/x"), s, z)
    assert (result.id, result.created, result.visible) == (0, False, False)
    assert _counts(queries) == before


def test_no_row_count_decreases_and_order_is_stable(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    counts = _counts(queries)
    steps = [
        lambda: db.save_company(_company("Zeta", "https://zeta.example"), s, z),
        lambda: db.save_company(_company("alpha", "https://alpha.example"), s, z),
        lambda: db.save_company(_company("Alpha", "https://alpha.example", source="https://y/"), s, z),  # noqa: E501
        lambda: db.save_company(_company("Mid", ""), s, z),
        lambda: db.set_company_status(1, CompanyStatus.ARCHIVED),
        lambda: db.add_contacts(1, [Contact(type="email", value="info@zeta.example", page=SRC)]),
    ]  # fmt: skip
    for step in steps:
        step()
        now = _counts(queries)
        assert all(now[t] >= counts[t] for t in counts)
        counts = now
    names = [c["name"] for c in queries.companies()]
    assert names == ["alpha", "Mid", "Zeta"]
    assert [c["name"] for c in queries.companies(status="archived")] == ["Zeta"]
    assert [c["name"] for c in queries.companies(search_id=s, status="new")] == ["alpha", "Mid"]
    assert queries.companies(search_id=99) == [] and queries.company(99) is None


def test_add_contacts_is_idempotent_and_validated(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    cid = db.save_company(_company(), s, z).id
    mail = Contact(type="email", value="info@example.nl", page=SRC)
    phone = Contact(type="phone", value="+31 40 123456", page=SRC)
    assert db.add_contacts(cid, [mail, phone]) == 2
    assert db.add_contacts(cid, [mail, phone]) == 0
    assert db.add_contacts(cid, []) == 0
    assert [c["type"] for c in queries.company(cid)["contacts"]] == ["email", "phone"]  # type: ignore[index]
    before = queries.count("contacts")
    for bad in (
        Contact(type="fax", value="x", page=SRC),
        Contact(type="email", value="  ", page=SRC),
        Contact(type="email", value="a@b.example", page="javascript:x"),
    ):
        with pytest.raises(ValueError):
            db.add_contacts(cid, [Contact(type="form", value=SRC, page=SRC), bad])
    assert queries.count("contacts") == before  # the whole batch is refused
    with pytest.raises(KeyError):
        db.add_contacts(99, [mail])


def test_set_search_zone_status(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    db.set_search_zone_status(s, z, "searching")
    assert queries.search_zones(s)[0]["status"] == "searching"
    with pytest.raises(ValueError):
        db.set_search_zone_status(s, z, "nope")
    with pytest.raises(KeyError):
        db.set_search_zone_status(s, 99, "done")
    assert queries.search_zones(s)[0]["status"] == "searching"


def test_archived_matched_by_name_only_is_not_visible(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    a = db.save_company(_company(website=""), s, z)
    db.set_company_status(a.id, CompanyStatus.ARCHIVED)
    again = db.save_company(_company(website="", source="https://q.example/"), s, z)
    assert (again.id, again.created, again.visible) == (a.id, False, False)
    assert queries.count("companies") == 1


def test_no_domain_company_matching_archived_row_with_domain(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    a = db.save_company(_company(), s, z)
    db.set_company_status(a.id, CompanyStatus.ARCHIVED)
    again = db.save_company(_company(website="", source="https://q.example/"), s, z)
    assert (again.created, again.visible) == (False, False)
    assert queries.count("companies") == 1


def test_is_excluded_domain_normalizes_and_ignores_subdomains(
    db: DatabaseManager, queries: Queries
) -> None:
    db._write("INSERT INTO exclusions (domain, reason, at) VALUES ('bad.example', '', 't')")
    for form in ("www.Bad.example", "https://WWW.bad.example/x", "bad.example."):
        assert queries.is_excluded_domain(form), form
    assert not queries.is_excluded_domain("shop.bad.example")  # subdomains are separate


def test_zone_must_be_linked_to_the_search(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    other = db.create_search(1, "62", "50-249")
    before = _counts(queries)
    with pytest.raises(ValueError, match="not part of search"):
        db.save_company(_company(), other, z)
    assert _counts(queries) == before


def test_email_contacts_are_lower_cased(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    cid = db.save_company(_company(), s, z).id
    assert db.add_contacts(cid, [Contact(type="email", value=" Info@X.it ", page=SRC)]) == 1
    assert db.add_contacts(cid, [Contact(type="email", value="info@x.it", page=SRC)]) == 0
    assert queries.company(cid)["contacts"][0]["value"] == "info@x.it"  # type: ignore[index]


def test_refound_contact_missing_company_with_a_website_goes_back_to_new(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    first = db.save_company(_company(website=""), s, z)
    db.set_company_status(first.id, CompanyStatus.CONTACT_MISSING)
    before = _counts(queries)
    s2 = db.create_search(1, "62", "50-249")
    (z2,) = db.save_proposed_zones(
        s2, [Zone(name="Delft", country="NL", reason="r", sources=[SourceLink(url=SRC)])]
    )
    again = db.save_company(_company(source="https://b.example/"), s2, z2)
    assert again.id == first.id and again.visible and not again.created
    row = queries.company(first.id)
    assert row["website"] == "https://www.example.nl/" and row["status"] == "new"  # type: ignore[index]
    assert (row["search_id"], row["zone_id"]) == (s2, z2)  # type: ignore[index]
    history = queries._conn.execute(
        "SELECT from_status, to_status, note FROM status_history WHERE company_id = ? "
        "ORDER BY id DESC LIMIT 1",
        (first.id,),
    ).fetchone()
    assert tuple(history) == ("contact_missing", "new", "website found")
    after = _counts(queries)
    assert after["status_history"] == before["status_history"] + 1
    assert all(after[t] >= before[t] for t in TABLES)


def test_refound_contact_missing_with_a_zone_outside_the_search_is_not_reassigned(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int]
) -> None:
    s, z = ids
    first = db.save_company(_company(website=""), s, z)
    db.set_company_status(first.id, CompanyStatus.CONTACT_MISSING)
    s2 = db.create_search(1, "62", "50-249")  # zone z is not part of s2
    db.save_company(_company(source="https://b.example/"), s2, z)
    row = queries.company(first.id)
    assert row["status"] == "new" and row["website"] == "https://www.example.nl/"  # type: ignore[index]
    assert (row["search_id"], row["zone_id"]) == (s, z)  # type: ignore[index]


@pytest.mark.parametrize(
    "status",
    [CompanyStatus.TO_EVALUATE, CompanyStatus.CONTACTED, CompanyStatus.ARCHIVED],
)
def test_refound_company_with_other_status_keeps_it(
    db: DatabaseManager, queries: Queries, ids: tuple[int, int], status: CompanyStatus
) -> None:
    s, z = ids
    first = db.save_company(_company(website=""), s, z)
    db.set_company_status(first.id, status)
    before = _counts(queries)
    db.save_company(_company(source="https://b.example/"), s, z)
    row = queries.company(first.id)
    assert row["status"] == status.value and row["website"] == "https://www.example.nl/"  # type: ignore[index]
    after = _counts(queries)
    assert after["status_history"] == before["status_history"]
    assert all(after[t] >= before[t] for t in TABLES)
