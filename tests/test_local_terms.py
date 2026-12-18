"""Local-language terms (file, loader, prompts) and the organisation-name filter."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.agents.prompts import (
    COMPANIES_SYSTEM,
    EXTRACT_SYSTEM,
    FIND_SITES_SYSTEM,
    HUBS_SYSTEM,
    SOURCES_SYSTEM,
)
from app.common.errors import ConfigError
from app.common.local_terms import LOCAL_TERMS_FILE, LazyLocalTerms, LocalTerms
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.manual.model import Manual
from tests.helpers import Env, build_manual
from tests.test_companies_agent import co, find, is_sources_call, scripted, src
from tests.test_companies_lists import Rig, extracted, listing, page

LINE = "local-language search:"
COUNTRIES = "ES PT IT FR DE AT CH NL BE LU PL CZ SK HU RO BG GR SE DK FI NO IE GB EE LV LT SI HR"


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Iterator[Env]:
    yield Env(db, queries)


@pytest.fixture
def manual(env: Env) -> Manual:
    return build_manual(
        env,
        {
            "ideal_client.sectors": ["software"],
            "ideal_client.size": "50-249",
            "zones.countries": ["NL", "ES"],
        },
    )


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "local_terms.toml"
    path.write_text(text, encoding="utf-8")
    return path


# --- the file and the loader ---------------------------------------------------------------------
def test_the_real_file_has_every_country_with_terms() -> None:
    terms = LocalTerms.load(LOCAL_TERMS_FILE)
    assert set(COUNTRIES.split()) <= set(terms.countries)
    for code in COUNTRIES.split():
        entry = terms.lookup(code)
        assert entry is not None and entry.language and 6 <= len(entry.terms) <= 8, code
    es = terms.lookup("es")  # any case
    assert es is not None and "Catalan" in es.language and "socios" in es.terms
    assert "empresas asociadas" in es.terms and "expositores" in es.terms
    nl = terms.lookup("NL")
    assert nl is not None and {"leden", "deelnemers", "exposanten"} <= set(nl.terms)


def test_accents_stay_intact() -> None:
    terms = LocalTerms.load(LOCAL_TERMS_FILE)
    es, fr, de = terms.lookup("ES"), terms.lookup("FR"), terms.lookup("DE")
    assert es is not None and "clúster" in es.terms and "cámara de comercio" in es.terms
    assert fr is not None and "entreprises adhérentes" in fr.terms
    assert de is not None and "Mitglieder" in de.terms
    raw = LOCAL_TERMS_FILE.read_bytes()
    assert "cámara".encode() in raw and b"\xef\xbf\xbd" not in raw  # UTF-8, no replacement char


def test_unknown_country_is_none() -> None:
    terms = LocalTerms.load(LOCAL_TERMS_FILE)
    assert terms.lookup("ZZ") is None and terms.lookup("") is None


def test_valid_file(tmp_path: Path) -> None:
    terms = LocalTerms.load(write(tmp_path, '[NL]\nlanguage = "Dutch"\nterms = ["leden", "x"]\n'))
    entry = terms.lookup("NL")
    assert entry is not None and entry.terms == ("leden", "x")
    assert entry.line() == "local-language search: Dutch; terms: leden, x"


@pytest.mark.parametrize(
    "text",
    [
        "",  # no country
        '[nl]\nlanguage = "Dutch"\nterms = ["a"]\n',  # code not in capitals
        '[NLD]\nlanguage = "Dutch"\nterms = ["a"]\n',
        '[NL]\nterms = ["a"]\n',  # no language
        '[NL]\nlanguage = "Dutch"\n',  # no terms
        '[NL]\nlanguage = "Dutch"\nterms = []\n',
        '[NL]\nlanguage = "Dutch"\nterms = ["a", " "]\n',
        '[NL]\nlanguage = "Dutch"\nterms = ["a", "a"]\n',
        '[NL]\nlanguage = " "\nterms = ["a"]\n',
        '[NL]\nlanguage = "Dutch"\nterms = ["a"]\nextra = 1\n',
        "this is not toml [",
    ],
)
def test_bad_file_raises_config_error(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError):
        LocalTerms.load(write(tmp_path, text))


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        LocalTerms.load(tmp_path / "missing.toml")


def test_lazy_loader_never_raises(tmp_path: Path) -> None:
    bad = LazyLocalTerms(tmp_path / "missing.toml")  # creating it reads nothing
    assert bad.lookup("NL") is None and bad.lookup("ES") is None
    good = LazyLocalTerms(write(tmp_path, '[NL]\nlanguage = "Dutch"\nterms = ["leden"]\n'))
    entry = good.lookup("NL")
    assert entry is not None and entry.language == "Dutch"


# --- prompts -------------------------------------------------------------------------------------
def test_prompts_ask_for_local_language_and_exclude_organisations() -> None:
    for system in (SOURCES_SYSTEM, COMPANIES_SYSTEM, FIND_SITES_SYSTEM):
        assert "English AND in the local language" in system
    assert "English AND in the local languages" in HUBS_SYSTEM
    for system in (EXTRACT_SYSTEM, COMPANIES_SYSTEM):
        assert "Organisations are not companies" in system
        assert "sources, not results" in system and "association" in system


# --- the context of the calls --------------------------------------------------------------------
def test_sources_and_company_calls_carry_the_terms_in_one_block(env: Env, manual: Manual) -> None:
    agent = env.companies_agent(scripted([{"companies": [co()]}], sources=[]))
    agent.find_companies(manual, "Barcelona", "ES", "software", "50-249")
    calls = env.backend.calls
    assert len(calls) == 2  # sources + one company call
    open_, close = env.settings.llm.data_open, env.settings.llm.data_close
    for request in calls:
        assert request.user.count(open_) == 1 and request.user.count(close) == 1
        block = request.user.split(open_)[1].split(close)[0]
        assert f"{LINE} Spanish (and Catalan" in block
        assert "terms: socios, empresas asociadas, expositores, directorio de empresas" in block
        assert "zone country: ES" in block


def test_dutch_zone_gets_dutch_terms(env: Env, manual: Manual) -> None:
    find(env, manual, [co()])
    sources_call = env.backend.calls[0]
    assert is_sources_call(sources_call)
    assert f"{LINE} Dutch; terms: leden, deelnemers, exposanten" in sources_call.user


def test_unknown_country_has_no_line(env: Env, manual: Manual) -> None:
    agent = env.companies_agent(scripted([{"companies": []}]))
    agent.find_companies(manual, "Atlantis", "ZZ", "software", "50-249")
    assert env.backend.calls and all(LINE not in c.user for c in env.backend.calls)


def test_bad_terms_file_does_not_break_the_search(env: Env, manual: Manual, tmp_path: Path) -> None:
    agent = env.companies_agent(scripted([{"companies": [co()]}]))
    agent._local_terms = LazyLocalTerms(tmp_path / "missing.toml")
    result = agent.find_companies(manual, "Eindhoven", "NL", "software", "50-249")
    assert len(result.companies) == 1 and all(LINE not in c.user for c in env.backend.calls)


def test_reader_flow_websites_call_has_the_line_extract_does_not(env: Env, manual: Manual) -> None:
    names = ["Alpha BV", "Beta BV", "Gamma BV", "Delta BV", "Epsilon BV", "Zeta BV"]
    rig = Rig(env, [src(1)], lambda r: extracted(*names, site=False))
    rig.web.add(page(1), listing(*names))
    rig.run(manual)
    assert LINE in rig.steps("sources")[0].user
    assert LINE in rig.steps("sites")[0].user
    assert LINE not in rig.steps("extract")[0].user  # no web search there


def test_hubs_context_has_the_terms_of_the_manual_countries(env: Env, manual: Manual) -> None:
    backend = FakeBackend([{"zones": []}])
    env.agent(backend).find_zones(manual, "software", "50-249")
    user = backend.calls[0].user
    assert f"{LINE} Dutch; terms: leden" in user and f"{LINE} Spanish" in user
    assert user.count(LINE) == 2


def test_hubs_without_known_countries_has_no_line(env: Env) -> None:
    manual = build_manual(env, {"zones.countries": ["ZZ"]})
    backend = FakeBackend([{"zones": []}])
    env.agent(backend).find_zones(manual, "software", "50-249")
    assert LINE not in backend.calls[0].user


# --- organisation-name filter --------------------------------------------------------------------
@pytest.mark.parametrize(
    "name",
    [
        "Brainport Cluster",
        "Dutch Robotics Association",
        "Associazione Robotica Italiana",
        "Asociación Española de Robótica",
        "Vereniging Hightech",
        "Verband Deutscher Maschinenbauer",
        "Fundación Tecnológica",
        "Stichting Brainport",
        "Camera di Commercio",
        "Kamer van Koophandel",
        "Eindhoven Chamber",
        "Robotics Network",
        "Netwerk",
        "Cluster",
        "Cluster Mechatronica",
        "Europe Foundation",
        "Mechatronics Consortium",
        "Spanish Federación",
    ],
)
def test_organisation_names_are_dropped_and_counted(env: Env, manual: Manual, name: str) -> None:
    result = find(env, manual, [co(name, website="https://org.example/"), co("Acme BV")])
    assert [c.name for c in result.companies] == ["Acme BV"]
    assert result.dropped == 1


@pytest.mark.parametrize(
    "name",
    [
        "Network Solutions BV",  # the word is not at the end
        "Clustering BV",  # only whole words
        "Verbandsstoffe GmbH",
        "Association Tech Group Solutions",
        "Acme Networks",
        "Foundation Medicine Labs",
        "Chamberlain Robotics",
    ],
)
def test_conservative_names_are_kept(env: Env, manual: Manual, name: str) -> None:
    result = find(env, manual, [co(name)])
    assert [c.name for c in result.companies] == [name] and result.dropped == 0


def test_organisation_filter_in_the_reader_flow(env: Env, manual: Manual) -> None:
    names = ["Brainport Industries Cluster", *[f"Firm {c}" for c in "ABCDE"]]
    rig = Rig(env, [src(1)], lambda r: extracted(*names))
    rig.web.add(page(1), listing(*names))
    result = rig.run(manual)
    assert len(result.companies) == 5 and result.dropped == 1
