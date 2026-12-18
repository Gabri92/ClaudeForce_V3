"""Profile input for the Manual agent: a PDF, a page or a text becomes plain text (ADR 0005).

The text is still untrusted data: it goes to the model only between the Gateway delimiters.
A page is read only by the Page Reader, which refuses LinkedIn and search engines.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Literal

from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.common.errors import ManualError
from app.common.models import ReadStatus
from app.common.settings import Settings
from app.reader.reader import PageReader
from app.reader.urlcheck import strip_userinfo

USER_REF = "user"
_BLANK = re.compile(r"\s+")
_NOT_READ = {
    ReadStatus.BLOCKED_BY_LIST: (
        "Questo sito non si legge in modo automatico (LinkedIn e i motori di ricerca non si "
        "leggono mai). Incolla il testo del profilo o carica il PDF."
    ),
    ReadStatus.BLOCKED_BY_ROBOTS: (
        "Il sito non permette la lettura automatica (robots.txt). "
        "Incolla il testo del profilo o carica il PDF."
    ),
    ReadStatus.UNREACHABLE: "Il sito non è raggiungibile. Riprova più tardi o incolla il testo.",
    ReadStatus.ERROR: "La pagina non si può leggere. Incolla il testo del profilo o carica il PDF.",
}


@dataclass(frozen=True)
class ProfileSource:
    """What the user gives: PDF bytes, an URL or a text."""

    kind: Literal["pdf", "url", "text"]
    data: bytes | str


@dataclass(frozen=True)
class ExtractedProfile:
    text: str
    ref: str  # the URL for a page, "user" for a PDF or a text


def extract_profile_text(
    source: ProfileSource, reader: PageReader, settings: Settings
) -> ExtractedProfile:
    """Plain text of the profile, cut at max_input_chars. Raises ManualError (Italian message)."""
    limit = settings.profile.max_input_chars
    if source.kind == "pdf" and isinstance(source.data, bytes):
        text, ref = _from_pdf(source.data, settings), USER_REF
    elif source.kind == "url" and isinstance(source.data, str):
        url = source.data.strip()
        text, ref = _from_page(url, reader)
    elif source.kind == "text" and isinstance(source.data, str):
        text, ref = source.data.strip(), USER_REF
    else:
        raise ManualError("Profilo non valido: indica un PDF, un indirizzo web o un testo.")
    text = text[:limit].strip()
    if not text:
        raise ManualError("Il profilo è vuoto: incolla il testo o carica un altro file.")
    return ExtractedProfile(text, ref)


def _from_pdf(data: bytes, settings: Settings) -> str:
    cfg = settings.profile
    if len(data) > cfg.max_pdf_bytes:
        raise ManualError(
            f"Il PDF è troppo grande (massimo {cfg.max_pdf_bytes // 1_000_000} MB). "
            "Carica un file più piccolo o incolla il testo."
        )
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted:
            raise ManualError("Il PDF è protetto da password: salvane una copia senza protezione.")
        parts: list[str] = []
        size = 0
        for page in pdf.pages[: cfg.max_pdf_pages]:
            text = (page.extract_text() or "").strip()
            parts.append(text)
            size += len(text)
            if size >= cfg.max_input_chars:
                break
    except ManualError:
        raise
    except Exception as exc:  # pypdf raises many kinds of errors on hostile files
        raise ManualError("Il file non è un PDF leggibile. Carica un altro file.") from exc
    text = "\n".join(p for p in parts if p).strip()
    if not text:
        raise ManualError(
            "Il PDF non contiene testo leggibile (forse è una scansione). "
            "Incolla il testo del profilo."
        )
    return text


def _from_page(url: str, reader: PageReader) -> tuple[str, str]:
    """Plain text of the page read and the address it came from (no credentials)."""
    if not url:
        raise ManualError("Indirizzo web mancante.")
    result = reader.read(url)
    if result.status is not ReadStatus.OK:
        message = _NOT_READ.get(result.status, _NOT_READ[ReadStatus.ERROR])
        reason = f" Motivo: {result.reason}." if result.reason else ""
        raise ManualError(message + reason)
    soup = BeautifulSoup(result.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    return _BLANK.sub(" ", soup.get_text(" ")).strip(), strip_userinfo(result.url)
