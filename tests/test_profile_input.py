"""Profile input: PDF, page and text become plain text; limits and refusals (contract test 4)."""

from pathlib import Path

import pytest

from app.common.errors import ManualError
from app.common.settings import ROOT, load_settings
from app.db.manager import DatabaseManager
from app.manual.profile_input import ProfileSource, extract_profile_text
from app.reader.reader import PageReader
from tests.fakes.web import FakeClock, FakeWeb


def make_pdf(pages: list[str]) -> bytes:
    """A minimal valid PDF with one line of Helvetica text per page."""
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return out


@pytest.fixture
def settings():
    return load_settings(ROOT / "config.toml", Path("missing.env"))


def _reader(settings, db: DatabaseManager, web: FakeWeb) -> PageReader:
    clock = FakeClock()
    return PageReader(
        settings,
        db,
        web.client(),
        clock=clock.now,
        sleep=clock.sleep,
        resolver=lambda host: ["93.184.216.34"],
    )


def test_pdf_text_is_extracted_with_user_ref(settings, db) -> None:
    reader = _reader(settings, db, FakeWeb())
    out = extract_profile_text(
        ProfileSource("pdf", make_pdf(["Python developer"])), reader, settings
    )
    assert "Python developer" in out.text and out.ref == "user"


def test_pdf_over_the_size_limit_is_refused(settings, db) -> None:
    reader = _reader(settings, db, FakeWeb())
    big = b"%PDF-" + b"0" * settings.profile.max_pdf_bytes
    with pytest.raises(ManualError, match="troppo grande"):
        extract_profile_text(ProfileSource("pdf", big), reader, settings)


def test_pdf_reads_only_the_page_limit(settings, db) -> None:
    reader = _reader(settings, db, FakeWeb())
    pages = [f"PageNumber{i}" for i in range(settings.profile.max_pdf_pages + 3)]
    out = extract_profile_text(ProfileSource("pdf", make_pdf(pages)), reader, settings)
    assert f"PageNumber{settings.profile.max_pdf_pages - 1}" in out.text
    assert f"PageNumber{settings.profile.max_pdf_pages}" not in out.text


def test_pdf_without_text_or_broken_is_refused_in_italian(settings, db) -> None:
    reader = _reader(settings, db, FakeWeb())
    with pytest.raises(ManualError, match="non contiene testo"):
        extract_profile_text(ProfileSource("pdf", make_pdf([""])), reader, settings)
    with pytest.raises(ManualError, match="non è un PDF"):
        extract_profile_text(ProfileSource("pdf", b"not a pdf at all"), reader, settings)


def test_text_is_stripped_and_cut(settings, db) -> None:
    reader = _reader(settings, db, FakeWeb())
    long = "  " + "a" * (settings.profile.max_input_chars + 50) + "  "
    out = extract_profile_text(ProfileSource("text", long), reader, settings)
    assert len(out.text) == settings.profile.max_input_chars and out.ref == "user"
    with pytest.raises(ManualError, match="vuoto"):
        extract_profile_text(ProfileSource("text", "   "), reader, settings)


def test_url_goes_through_the_reader_and_becomes_plain_text(settings, db, queries) -> None:
    web = FakeWeb()
    url = "https://portfolio.example/me"
    web.add(url, "<html><script>evil()</script><body><h1>Ada</h1><p>Rust  dev</p></body></html>")
    out = extract_profile_text(ProfileSource("url", url), _reader(settings, db, web), settings)
    assert out.text == "Ada Rust dev" and out.ref == url
    assert web.requested(url) and queries.page_reads()[0]["status"] == "ok"


def test_4_linkedin_profile_url_is_refused_without_any_request(settings, db) -> None:
    """Contract test 4: LinkedIn never goes out on the network; the message says what to do."""
    web = FakeWeb()
    with pytest.raises(ManualError, match="LinkedIn") as exc:
        extract_profile_text(
            ProfileSource("url", "https://www.linkedin.com/in/someone"),
            _reader(settings, db, web),
            settings,
        )
    assert "PDF" in str(exc.value) and web.requests == []


def test_url_robots_and_errors_name_the_reason(settings, db) -> None:
    web = FakeWeb()
    web.add_robots("https://closed.example", "User-agent: *\nDisallow: /")
    web.add("https://closed.example/me", "secret")
    with pytest.raises(ManualError, match="robots"):
        extract_profile_text(
            ProfileSource("url", "https://closed.example/me"), _reader(settings, db, web), settings
        )
    with pytest.raises(ManualError, match="HTTP 404"):
        extract_profile_text(
            ProfileSource("url", "https://open.example/none"), _reader(settings, db, web), settings
        )


def test_hostile_pdf_errors_become_manual_errors(settings) -> None:
    from app.common.errors import ManualError
    from app.manual.profile_input import ProfileSource, extract_profile_text

    for junk in (b"%PDF-1.4\n" + b"\x00" * 200, b"%PDF-1.7\n1 0 obj << /Length -1 >> stream\n"):
        with pytest.raises(ManualError):
            extract_profile_text(ProfileSource("pdf", junk), None, settings)  # type: ignore[arg-type]
