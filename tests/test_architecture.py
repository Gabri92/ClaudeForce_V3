"""Structure rules of STRUTTURA.md and secrets rules, checked on the source (tests 13, 15)."""

import re
import subprocess
from pathlib import Path

APP = Path("app")


def _files(exclude_dirs: tuple[str, ...] = ()) -> list[Path]:
    return [p for p in APP.rglob("*.py") if not any(d in p.parts for d in exclude_dirs)]


def _offenders(pattern: str, allowed: tuple[str, ...]) -> list[str]:
    regex = re.compile(pattern, re.MULTILINE)
    return [
        str(p)
        for p in _files()
        if regex.search(p.read_text(encoding="utf-8"))
        and not any(a in p.as_posix() for a in allowed)
    ]


def test_only_the_db_package_imports_sqlite() -> None:
    assert _offenders(r"^\s*(import|from)\s+sqlite3\b", ("app/db/",)) == []


def test_only_the_manager_writes_to_the_database() -> None:
    sql = r"""["']\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP)\s"""
    assert _offenders(sql, ("app/db/manager.py",)) == []


def test_only_settings_reads_env() -> None:
    assert (
        _offenders(r"os\.environ|getenv|[\"']\.env[\"']|dotenv", ("app/common/settings.py",)) == []
    )


def test_modules_do_not_import_upwards() -> None:
    """common imports nothing from the other packages; gateway and reader do not import api."""
    lower = {"common": (), "db": ("common",), "gateway": ("common", "db"),
             "reader": ("common", "db"),
             "agents": ("common", "gateway", "reader", "manual", "companies"),
             "manual": ("common", "db", "gateway", "reader", "agents")}  # fmt: skip
    for package, allowed in lower.items():
        for path in (APP / package).glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for imported in re.findall(r"^(?:from|import)\s+app\.(\w+)", text, re.MULTILINE):
                assert imported in (package, *allowed), f"{path} imports app.{imported}"


def test_13_no_key_in_code_or_tracked_files() -> None:
    """Contract test 13: no API key in the repository; .env and data/ stay out of git."""
    key_like = re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}")
    tracked = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert ".env" not in tracked and not any(t.startswith("data/") for t in tracked)
    for name in tracked:
        path = Path(name)
        if path.suffix in {".py", ".toml", ".md", ".sql", ".txt", ".example"} and path.is_file():
            assert not key_like.search(path.read_text(encoding="utf-8")), name
    ignore = Path(".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignore and "data/" in ignore
