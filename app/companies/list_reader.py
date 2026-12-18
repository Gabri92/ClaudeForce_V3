"""Turn the HTML of a member list page into compact text for the LLM, and find its next page.

No JS, no network: the page comes from the Page Reader. The text is untrusted (contract
constraint 12): it is only cleaned and capped here, never interpreted, and it reaches the model
inside the single external data block of the Gateway. Links are rendered as `anchor <url>`:
absolute, web only, deduplicated, without blocked hosts (LinkedIn, search engines).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from app.common.normalize import normalize_name, site_domain
from app.common.urls import is_web_url
from app.reader.blocklist import BlockedSites

MAX_LINKS = 400  # links rendered per page: the rest stay as plain anchor text
MAX_ANCHOR_CHARS = 100
MAX_URL_CHARS = 300
MIN_NAME_TOKEN = 4  # shortest first name word that can identify a company by its domain
_WEBSITE_WORDS = frozenset(
    {"website", "web", "site", "sitio", "sito", "webseite", "homepage", "www"}
)  # anchor words that say "the company's own site"
_SOCIAL_HOSTS = (
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
    "youtu.be", "tiktok.com", "xing.com", "pinterest.com", "whatsapp.com", "wa.me", "t.me",
    "vimeo.com", "github.com", "flickr.com", "tumblr.com", "snapchat.com",
)  # fmt: skip
_SECOND_LEVEL = frozenset({"co", "com", "org", "net", "ac", "gov", "edu"})
_DROPPED_TAGS = ("script", "style", "nav", "footer", "noscript", "template", "svg", "iframe")
_NEXT_WORDS = frozenset(
    {
        "next", "next page", "siguiente", "volgende", "suivant", "weiter", "avanti", "successiva",
        "successivo", "seguente", "page 2", "pagina 2", "seite 2", "nächste", "nächste seite",
    }
)  # fmt: skip
_NEXT_SYMBOLS = frozenset({"»", "›", ">", ">>", "→", "next »", "next ›"})


def same_site(a: str, b: str) -> bool:
    """True if both URLs are on the same domain, or one is a subdomain of the other."""
    da, db = site_domain(a), site_domain(b)
    return bool(da and db) and (da == db or da.endswith("." + db) or db.endswith("." + da))


@dataclass(frozen=True)
class ListPage:
    text: str  # "" if nothing is left after the cleaning
    hosts: frozenset[str]  # domains of the links rendered in the text
    next_url: str  # "" if there is no next page
    urls: frozenset[str] = frozenset()  # the links rendered in the text (exact URLs)


def parse_list(
    html: str, base_url: str, blocklist: BlockedSites, max_chars: int, visited: set[str]
) -> ListPage:
    """One parse of the page: its text (one item per line, links as `anchor <url>`), the domains
    of the rendered links and the next page of the same list on the same site.

    A `rel="next"` link wins; otherwise a link whose text says "next" (or `»`, `page 2`, ...).
    Pages on another domain, blocked hosts and pages already visited are never returned.
    """
    soup = BeautifulSoup(html, "html.parser")
    next_url = _next_url(soup, base_url, blocklist, visited)  # before nav and footer are dropped
    for tag in soup(_DROPPED_TAGS):
        tag.decompose()
    seen: set[tuple[str, str]] = set()
    hosts: set[str] = set()
    urls: set[str] = set()
    rendered = 0
    for anchor in soup.find_all("a"):
        # No angle brackets in the anchor text: it cannot imitate a rendered `text <url>` link.
        text = " ".join(anchor.get_text(" ").replace("<", " ").replace(">", " ").split())
        text = text[:MAX_ANCHOR_CHARS].strip()
        url = _link_url(anchor, base_url, blocklist) if rendered < MAX_LINKS else ""
        if url and text and (text, url) not in seen:  # an image-only link has no line
            seen.add((text, url))
            hosts.add(site_domain(url))
            urls.add(url)
            rendered += 1
            piece = f"{text} <{url}>"
        else:
            piece = text
        anchor.replace_with(NavigableString(piece))
    out: list[str] = []
    total = 0
    for raw in soup.get_text("\n").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if total + len(line) + 1 > max_chars:
            if not out and max_chars > 0:  # one line longer than the cap: cut it, never drop it
                cut = line[:max_chars]
                out.append(cut.rsplit(" ", 1)[0] if " " in cut else cut)
            break
        total += len(line) + 1
        out.append(line)
    return ListPage("\n".join(out), frozenset(hosts), next_url, frozenset(urls))


def _next_url(
    soup: BeautifulSoup, base_url: str, blocklist: BlockedSites, visited: set[str]
) -> str:
    candidates: list[Tag] = [
        t for t in soup.find_all(["a", "link"], href=True) if "next" in _rel(t)
    ]
    candidates += [a for a in soup.find_all("a", href=True) if _says_next(a)]
    for tag in candidates:
        url = _link_url(tag, base_url, blocklist)
        if url and same_site(url, base_url) and _key(url) not in visited:
            return url
    return ""


def page_key(url: str) -> str:
    return _key(url)


def _key(url: str) -> str:
    return urldefrag(url)[0].rstrip("/").lower()


def _rel(tag: Tag) -> list[str]:
    rel = tag.get("rel")
    values = rel if isinstance(rel, list) else str(rel or "").split()
    return [str(v).lower() for v in values]


def _says_next(anchor: Tag) -> bool:
    text = " ".join(anchor.get_text(" ").split()).casefold()
    return text in _NEXT_SYMBOLS or text.strip(" »›>→.") in _NEXT_WORDS


def _link_url(tag: Tag, base_url: str, blocklist: BlockedSites | None) -> str:
    """Absolute web URL of the link, or "" (mailto, tel, javascript, blocked host, too long)."""
    href = tag.get("href")
    if not isinstance(href, str):
        return ""
    href = href.strip()
    if not href or href.startswith("#"):
        return ""
    try:
        url = urldefrag(urljoin(base_url, href))[0]
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    if not is_web_url(url) or len(url) > MAX_URL_CHARS or " " in url or "<" in url or ">" in url:
        return ""
    if blocklist is not None and blocklist.reason_for(host) is not None:
        return ""
    return url


def find_website(
    html: str,
    company_name: str,
    base_url: str,
    blocklist: BlockedSites | None = None,
    excluded_hosts: tuple[str, ...] | list[str] = (),
) -> str:
    """The company's own website (its home page) from the detail page the list gives it, or "".

    Candidates are the http(s) links to another domain than the page's, without blocked hosts,
    `excluded_hosts` (generic and quality aggregators) and social networks. Navigation and footer
    are not read. A candidate is "named" if its domain label is the company's first name word
    (4+ characters), or the whole name joined, or starts with it (a one-word name starts with
    the word); it is "worded" if its anchor text is exactly website/web/site/sitio/sito/webseite/
    homepage/www. One clear candidate wins; two different ones, or none, give "".
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_DROPPED_TAGS):
        tag.decompose()
    tokens = normalize_name(company_name).split()
    named: dict[str, str] = {}
    worded: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        url = _link_url(anchor, base_url, blocklist)
        domain = site_domain(url) if url else ""
        if not domain or same_site(url, base_url) or _host_in(domain, _SOCIAL_HOSTS):
            continue
        if _host_in(domain, excluded_hosts):
            continue
        home = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}/"
        text = " ".join(anchor.get_text(" ").split()).casefold().strip(".:,;()[]")
        if text in _WEBSITE_WORDS:
            worded.setdefault(domain, home)
        if _name_matches(tokens, _base_label(domain)):
            named.setdefault(domain, home)
    candidates = {**worded, **named}
    return next(iter(candidates.values())) if len(candidates) == 1 else ""


def _name_matches(tokens: list[str], label: str) -> bool:
    """The domain label carries the company name: the first long word, or the whole name joined.

    `smartsheet` is not `Smart Factory` (it only starts with its first word); a one-word name
    also matches labels that start with it (`Beta` and `betatech`).
    """
    label = label.replace("-", "")
    long_tokens = [t for t in tokens if len(t) >= MIN_NAME_TOKEN]
    if not long_tokens or not label:
        return False
    whole = "".join(tokens)
    if label in (long_tokens[0], whole) or label.startswith(whole):
        return True
    return len(tokens) == 1 and label.startswith(tokens[0])


def _base_label(domain: str) -> str:
    """The registrable label of a domain: `acme` for `shop.acme.example` and `acme.co.uk`."""
    labels = domain.split(".")
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2:
        return labels[-3]
    return labels[-2] if len(labels) >= 2 else labels[0]


def _host_in(host: str, hosts: tuple[str, ...] | list[str]) -> bool:
    return any(host == h or host.endswith("." + h) for h in (x.strip().lower() for x in hosts))
