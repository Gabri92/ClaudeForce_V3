"""Taxonomy: the file of sectors and size bands, and the checks on the user's choice."""

from pathlib import Path

import pytest

from app.common.errors import ConfigError, SearchError
from app.common.taxonomy import TAXONOMY_FILE, Taxonomy

BANDS = '["1-10", "11-50", "51-200", "201-500", "10001+"]'


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "taxonomy.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_real_file_loads() -> None:
    taxonomy = Taxonomy.load(TAXONOMY_FILE)
    assert len(taxonomy.sectors) == 35
    assert taxonomy.size_bands[0] == "1-10" and taxonomy.size_bands[-1] == "10001+"


def test_valid_file(tmp_path) -> None:
    taxonomy = Taxonomy.load(write(tmp_path, f'sectors = ["A", "B"]\nsize_bands = {BANDS}\n'))
    assert taxonomy.sectors == ("A", "B")
    assert taxonomy.size_bands[2] == "51-200"


@pytest.mark.parametrize(
    "text",
    [
        f"size_bands = {BANDS}\n",  # no sectors
        f"sectors = []\nsize_bands = {BANDS}\n",
        f'sectors = ["A", "A"]\nsize_bands = {BANDS}\n',
        f'sectors = ["A", " "]\nsize_bands = {BANDS}\n',
        'sectors = ["A"]\nsize_bands = []\n',
        'sectors = ["A"]\nsize_bands = ["1-10", "1-10"]\n',
        'sectors = ["A"]\nsize_bands = ["1-10", "abc"]\n',
        'sectors = ["A"]\nsize_bands = ["11-50", "1-10"]\n',  # not ascending
        'sectors = ["A"]\nsize_bands = ["10+", "11-50"]\n',  # open band not last
        'sectors = ["A"]\nsize_bands = ["50-10"]\n',  # reversed
        "sectors = [",  # not TOML
    ],
)
def test_bad_files_are_config_errors(tmp_path, text) -> None:
    with pytest.raises(ConfigError):
        Taxonomy.load(write(tmp_path, text))


def test_missing_file_is_a_config_error(tmp_path) -> None:
    with pytest.raises(ConfigError):
        Taxonomy.load(tmp_path / "none.toml")


def test_check_sector() -> None:
    taxonomy = Taxonomy.load(TAXONOMY_FILE)
    assert taxonomy.check_sector("Cybersicurezza") == "Cybersicurezza"
    for bad in ("cybersicurezza", "", "Altro"):
        with pytest.raises(SearchError) as error:
            taxonomy.check_sector(bad)
        assert error.value.kind == "invalid" and "Altro" not in str(error.value)


def test_check_sizes_is_canonical_and_deduplicated() -> None:
    taxonomy = Taxonomy.load(TAXONOMY_FILE)
    assert taxonomy.check_sizes(["201-500", "51-200", "201-500"]) == "51-200, 201-500"
    assert taxonomy.check_sizes(["10001+"]) == "10001+"


@pytest.mark.parametrize("bad", [[], ["51-200", "boh"], ["50-200"]])
def test_check_sizes_rejects_empty_and_unknown(bad) -> None:
    with pytest.raises(SearchError):
        Taxonomy.load(TAXONOMY_FILE).check_sizes(bad)
