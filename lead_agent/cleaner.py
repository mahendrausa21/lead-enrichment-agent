"""Turn raw HTML into compact markdown + high-signal hints, to keep LLM input small."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from markdownify import markdownify

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
LINKEDIN_RE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/(?:in|company)/[A-Za-z0-9\-_%]+", re.I)
JUNK_EMAIL_PARTS = ("sentry", "wixpress", "example.com", "domain.com", "yourcompany", "@2x", "u003e")
JUNK_EMAIL_SUFFIXES = (".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp", ".css", ".js")
NOISE_TAGS = ["script", "style", "svg", "noscript", "iframe", "canvas", "form", "template",
              "video", "audio", "picture", "img", "nav", "header", "button", "dialog"]


@dataclass
class Signals:
    """Facts pulled from raw HTML before it is stripped (footers/mailto/social links hold them)."""
    emails: list[str] = field(default_factory=list)
    linkedin: dict[str, str] = field(default_factory=dict)  # url -> anchor/context text


def normalize_linkedin(url: str) -> str:
    """linkedin.com/in/slug (lowercase, no scheme/query/trailing slash) for comparisons."""
    u = re.sub(r"^https?://(?:[a-z]{2,3}\.)?(?:www\.)?", "", url.strip().lower())
    return u.split("?")[0].split("#")[0].rstrip("/")


def _valid_email(e: str) -> bool:
    low = e.lower()
    return not (any(p in low for p in JUNK_EMAIL_PARTS) or low.endswith(JUNK_EMAIL_SUFFIXES))


def extract_signals(html: str) -> Signals:
    soup = BeautifulSoup(html, "html.parser")
    sig = Signals()
    found: dict[str, None] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            found[href[7:].split("?")[0].strip().lower()] = None
        elif LINKEDIN_RE.match(href):
            label = (a.get_text(" ", strip=True) or a.get("aria-label") or "").strip()
            if not label and a.parent is not None:  # icon-only link: use nearby text
                label = a.parent.get_text(" ", strip=True)[:80]
            sig.linkedin.setdefault(href.split("?")[0].rstrip("/"), label[:80])
    text = soup.get_text(" ", strip=True)
    for m in EMAIL_RE.findall(text):
        found[m.lower()] = None
    sig.emails = [e for e in found if EMAIL_RE.fullmatch(e) and _valid_email(e)]
    return sig


def extract_links(html: str, base_url: str) -> list[tuple[str, str]]:
    """(absolute_url, anchor_text) for every <a href>, fragments removed."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        out.append((urljoin(base_url, href).split("#")[0], a.get_text(" ", strip=True)[:80]))
    return out


def html_to_markdown(html: str, max_chars: int = 7_000) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(NOISE_TAGS):
        tag.decompose()
    for tag in soup.select('[aria-hidden="true"], [role="navigation"], [role="banner"], [hidden]'):
        tag.decompose()
    root = soup.find("main") or soup.body or soup
    md = markdownify(str(root), heading_style="ATX", strip=["a", "img"])
    seen: set[str] = set()
    lines: list[str] = []
    for raw in md.splitlines():
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        if len(line) < 140:  # drop repeated short boilerplate (carousels, duplicated CTAs)
            if line in seen:
                continue
            seen.add(line)
        lines.append(line)
    text = "\n".join(lines).strip()
    return text if len(text) <= max_chars else text[:max_chars].rsplit(" ", 1)[0] + " …[truncated]"
