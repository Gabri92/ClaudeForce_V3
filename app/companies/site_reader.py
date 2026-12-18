"""Read one company site through the Page Reader into a CompanyReport (no LLM, rule based).

Only public company contacts are kept (contract constraint 4): generic mailboxes, phones, the
contact form and the LinkedIn company page link (the link only, never read: constraint 2).
Nothing here raises for a web or parsing problem (constraint 8). The summary is untrusted text:
it is never interpreted here, and the Gateway delimits it before it reaches a model (12).

The summary is input for the Evaluator only: a CompanyReport is never stored in the database.
Emails and phone-like digit runs are removed from it by rule; names of people cannot be.
"""

from __future__ import annotations

import copy
import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from app.common.clock import utc_now_iso
from app.common.models import (
    CompanyReport,
    CompanyStatus,
    Contact,
    FoundCompany,
    ReadStatus,
)
from app.common.settings import Settings, SiteSettings
from app.common.urls import is_web_url
from app.reader.reader import PageReader

_MAX_TEXT = 200_000  # page text beyond this is ignored (bounds every scan)
_MAX_AT_SIGNS = 3000
_MAX_LOCAL, _MAX_DOMAIN = 64, 255
_LOCAL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._%+-")
_DOMAIN_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
_MAX_SUFFIX = 3  # letters or digits allowed after a generic mailbox name (info-it, info2)
_DIGIT_RUN = re.compile(r"\+?\d(?:[\s().\-/]?\d){6,}")
_PHONE_TEXT = re.compile(
    r"\b(?:tel|phone|telefono|call)\b[^0-9+]{0,15}(\+?\d[\d\s().\-/]{5,22}\d)", re.IGNORECASE
)
_PLACEHOLDER_DOMAINS = ("example.com", "example.org", "sentry", "wixpress", "domain.com")
_NO_REPLY = ("noreply", "no-reply", "donotreply", "do-not-reply")
_LINKEDIN_COMPANY = re.compile(r"^/company/([^/?#]+)", re.IGNORECASE)
_DROPPED_TAGS = ("script", "style", "nav", "noscript", "template", "svg", "iframe")


def status_for(report: CompanyReport) -> CompanyStatus:
    """Company status after the reading: no contact at all means contact_missing."""
    return CompanyStatus.CONTACT_MISSING if not report.contacts else CompanyStatus.TO_EVALUATE


def read_company_site(
    company: FoundCompany,
    reader: PageReader,
    settings: Settings,
    search_id: int | None = None,
) -> CompanyReport:
    """Read the home page and a few contact pages; never raises."""
    try:
        return _read(company, reader, settings, search_id)
    except Exception:  # a bad site never stops the search (contract constraint 8)
        return _report(company, ReadStatus.ERROR, [], "")


def _read(
    company: FoundCompany, reader: PageReader, settings: Settings, search_id: int | None
) -> CompanyReport:
    cfg = settings.site
    if not company.website:  # nothing to read: no call to the reader, no read logged as an error
        return _report(company, ReadStatus.ERROR, [], "")
    home = reader.read(company.website, search_id)
    if home.status is not ReadStatus.OK:
        # A LinkedIn company page is never read: only its link is kept.
        link = _linkedin_value(company.website)
        contacts = [Contact(type="linkedin_page", value=link, page=link)] if link else []
        return _report(company, home.status, contacts, "")

    home_soup = BeautifulSoup(home.text, "html.parser")  # parsed once, reused below
    summary = _summary(copy.copy(home_soup), cfg)
    pages: list[tuple[str, BeautifulSoup]] = [(home.url, home_soup)]
    for url in _contact_links(home_soup, home.url, cfg)[
        : max(settings.reader.max_pages_per_site - 1, 0)
    ]:
        page = reader.read(url, search_id)
        if page.status is ReadStatus.OK:
            pages.append((page.url, BeautifulSoup(page.text, "html.parser")))

    contacts = _extract_contacts(pages, cfg)
    return _report(company, ReadStatus.OK, contacts, summary)


def _report(
    company: FoundCompany, status: ReadStatus, contacts: list[Contact], summary: str
) -> CompanyReport:
    return CompanyReport(
        company=company,
        sources=[company.source_url],
        contacts=contacts,
        site_summary=summary,
        read_status=status,
        pages_date=utc_now_iso()[:10],
    )


# --- links to contact and about pages ------------------------------------------------------
def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host.removeprefix("www.")


def _contact_links(soup: BeautifulSoup, base: str, cfg: SiteSettings) -> list[str]:
    home_host = _host(base)
    home_clean = _clean(base)
    found: list[str] = []
    seen_urls: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        url = _clean(urljoin(base, href))
        if not is_web_url(url) or _host(url) != home_host or url == home_clean or url in seen_urls:
            continue
        haystack = f"{a.get_text(' ', strip=True)} {urlsplit(url).path}".lower()
        if any(k in haystack for k in cfg.contact_keywords):
            found.append(url)
            seen_urls.add(url)
    return found


def _clean(url: str) -> str:
    """The address without query string and fragment (no tracking parameters)."""
    parts = urlsplit(url)
    return parts._replace(query="", fragment="").geturl()


# --- contacts -------------------------------------------------------------------------------
def _extract_contacts(pages: list[tuple[str, BeautifulSoup]], cfg: SiteSettings) -> list[Contact]:
    emails: list[Contact] = []
    phones: list[Contact] = []
    forms: list[Contact] = []
    links: list[Contact] = []
    seen: set[tuple[str, str]] = set()

    def add(bucket: list[Contact], kind: str, value: str, key: str, page: str) -> None:
        if (kind, key) in seen or not is_web_url(page):
            return
        seen.add((kind, key))
        bucket.append(Contact(type=kind, value=value, page=page))

    for url, soup in pages:
        for tag in soup(["script", "style", "template"]):
            tag.decompose()
        candidates: list[str] = []
        phone_candidates: list[str] = []
        for a in soup.find_all("a", href=True):
            href = str(a["href"]).strip()
            low = href.lower()
            if low.startswith("mailto:"):
                candidates.append(unquote(href[7:].split("?")[0]))
            elif low.startswith("tel:"):
                phone_candidates.append(unquote(href[4:]))
            else:
                link = _linkedin_value(urljoin(url, href))
                if link:
                    add(links, "linkedin_page", link, link.lower(), url)
        text = soup.get_text(" ", strip=True)[:_MAX_TEXT]
        candidates.append(text)
        phone_candidates += _PHONE_TEXT.findall(text)

        for raw in candidates:
            for start, end in _email_spans(raw):
                email = raw[start:end].lower()
                if _is_company_email(email, cfg):
                    add(emails, "email", email, email, url)
        for raw in phone_candidates:
            phone = _normalize_phone(raw)
            if phone:
                add(phones, "phone", phone, re.sub(r"\D", "", phone), url)
        if any(_is_contact_form(f) for f in soup.find_all("form")):
            add(forms, "form", url, url, url)

    cap = cfg.max_contacts_per_type
    return emails[:cap] + phones[:cap] + forms[:cap] + links[:cap]


def _is_company_email(email: str, cfg: SiteSettings) -> bool:
    """Generic company mailboxes only; personal ones and placeholders are dropped (GDPR)."""
    local, _, domain = email.partition("@")
    if any(p in domain for p in _PLACEHOLDER_DOMAINS) or local in _NO_REPLY:
        return False
    return any(_matches_mailbox(local, box) for box in cfg.generic_mailboxes)


def _matches_mailbox(local: str, box: str) -> bool:
    """The exact mailbox, or it plus at most 3 letters/digits (info2, info-it, info.it)."""
    if local == box:
        return True
    if not local.startswith(box):
        return False
    rest = local[len(box) :]
    if rest[0] in ".-_":
        rest = rest[1:]
    return 1 <= len(rest) <= _MAX_SUFFIX and rest.isascii() and rest.isalnum()


def _email_spans(text: str) -> list[tuple[int, int]]:
    """Spans of email addresses, found around each '@' in a bounded window (linear time)."""
    spans: list[tuple[int, int]] = []
    text = text[:_MAX_TEXT]
    pos = text.find("@")
    count = 0
    while pos != -1 and count < _MAX_AT_SIGNS:
        count += 1
        start = pos
        while start > 0 and pos - start < _MAX_LOCAL and text[start - 1] in _LOCAL_CHARS:
            start -= 1
        end = pos + 1
        while end < len(text) and end - pos <= _MAX_DOMAIN and text[end] in _DOMAIN_CHARS:
            end += 1
        domain = text[pos + 1 : end].rstrip(".-")
        end = pos + 1 + len(domain)
        tld = domain.rpartition(".")[2]
        if start < pos and "." in domain and tld.isalpha() and len(tld) >= 2:
            spans.append((start, end))
        pos = text.find("@", max(end, pos + 1))
    return spans


def _redact(text: str) -> str:
    """Remove every email address and phone-like digit run (the summary may reach a model)."""
    text = text[:_MAX_TEXT]
    out: list[str] = []
    last = 0
    for start, end in _email_spans(text):
        if start >= last:
            out.append(text[last:start])
            last = end
    out.append(text[last:])
    return _DIGIT_RUN.sub("", "".join(out))


def _normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if not 7 <= len(digits) <= 15:
        return None
    return ("+" if raw.strip().startswith("+") else "") + digits


def _is_contact_form(form: Tag) -> bool:
    if form.find("textarea") is None:
        return False
    inputs = form.find_all("input")
    return any(str(i.get("type", "text")).lower() in ("text", "email") for i in inputs)


def _linkedin_value(url: str) -> str | None:
    """Link to a LinkedIn company page (never a personal profile); only the link is kept."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or not (
        host == "linkedin.com" or host.endswith(".linkedin.com")
    ):
        return None
    match = _LINKEDIN_COMPANY.match(parts.path)
    if not match:
        return None
    return f"https://{host}/company/{match.group(1)}"


# --- summary --------------------------------------------------------------------------------
def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _summary(soup: BeautifulSoup, cfg: SiteSettings) -> str:
    """Rule-based summary of the home page (consumes the soup), emails and digit runs removed."""
    title = _squash(soup.title.get_text(" ")) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.IGNORECASE)})
    description = _squash(str(meta.get("content", ""))) if isinstance(meta, Tag) else ""
    for tag in soup(list(_DROPPED_TAGS)):
        tag.decompose()
    headings = [t for h in soup.find_all(["h1", "h2"]) if (t := _squash(h.get_text(" ")))]
    paragraphs = [t for p in soup.find_all("p") if (t := _squash(p.get_text(" ")))]
    parts: list[str] = []
    size = 0
    for part in [title, description, *headings[: cfg.max_headings], *paragraphs]:
        clean = _squash(_redact(part[: cfg.max_summary_chars]))
        if clean:
            parts.append(clean)
            size += len(clean) + 3
        if size >= cfg.max_summary_chars:
            break
    return " | ".join(parts)[: cfg.max_summary_chars]
