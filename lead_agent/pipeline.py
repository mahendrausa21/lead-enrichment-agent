"""Orchestration: crawl -> clean -> (search) -> LLM -> validate. One failing domain never stops the run."""
from __future__ import annotations

import logging
import re
import time

import instructor

from .browser import BrowserSession, PageResult
from .cleaner import (EMAIL_RE, LINKEDIN_RE, Signals, extract_links, extract_signals,
                      html_to_markdown, normalize_linkedin)
from .config import Settings
from .discovery import pick_subpages
from .extractor import extract_company_intel
from .models import CompanyIntel, DomainResult
from .search import TavilySearch

log = logging.getLogger(__name__)


def normalize_domain(raw: str) -> str:
    d = re.sub(r"^https?://", "", raw.strip().lower()).split("/")[0]
    return d.removeprefix("www.")


# ---------- crawling ----------
def _crawl(domain: str, session: BrowserSession, settings: Settings, result: DomainResult) -> list[PageResult]:
    ctx = session.new_context()
    pages: list[PageResult] = []
    try:
        home: PageResult | None = None
        for base in (f"https://{domain}", f"https://www.{domain}", f"http://{domain}"):
            attempt = session.fetch(ctx, base)
            if attempt.ok:
                home = attempt
                break
            result.warnings.append(f"homepage {base}: {attempt.error}")
        if home is None:
            return pages
        pages.append(home)
        links = extract_links(home.html, home.final_url or home.url)
        for url in pick_subpages(home.final_url or home.url, links, limit=settings.max_pages - 1):
            page = session.fetch(ctx, url)
            if page.ok:
                pages.append(page)
            else:
                result.warnings.append(f"{url}: {page.error}")  # 404s on guessed paths are expected
    finally:
        ctx.close()
    return pages


# ---------- context building ----------
def _build_context(pages: list[PageResult], search_text: str, settings: Settings) -> tuple[str, str]:
    """Returns (llm_context, grounding_corpus). Raw HTML never reaches the LLM."""
    signals = Signals()
    for p in pages:
        s = extract_signals(p.html)
        signals.emails += [e for e in s.emails if e not in signals.emails]
        signals.linkedin.update(s.linkedin)

    parts: list[str] = ["## SIGNALS (extracted from page HTML)"]
    parts.append("Emails: " + (", ".join(signals.emails[:15]) or "none found"))
    parts.append("LinkedIn links: " + (
        "; ".join(f"{label or '?'} -> {url}" for url, label in list(signals.linkedin.items())[:25]) or "none found"))

    budget = settings.max_total_chars
    for p in pages:
        if budget <= 500:
            break
        md = html_to_markdown(p.html, min(settings.max_chars_per_page, budget))
        budget -= len(md)
        parts.append(f"\n## PAGE: {p.final_url or p.url}\n{md}")
    if search_text:
        parts.append(f"\n## EXTERNAL SEARCH RESULTS\n{search_text}")
    context = "\n".join(parts)
    return context, context.lower()


# ---------- post-processing ----------
def _repair_role(role: str | None, context: str) -> str | None:
    """Extend a role the LLM cut off mid-word (e.g. 'Head of Produ') using the source text."""
    if not role:
        return role
    if re.search(re.escape(role) + r"(?![A-Za-z])", context, re.I):
        return role  # appears in the source as a complete phrase
    m = re.search(r"(?i:" + re.escape(role) + r")[a-z]+", context)  # continuation must be lowercase
    return m.group(0) if m else role


def _ground(intel: CompanyIntel, context: str) -> CompanyIntel:
    """Drop anything the LLM output that isn't actually present in the source text (anti-hallucination)."""
    corpus_lower = context.lower()
    corpus_li = {normalize_linkedin(u) for u in LINKEDIN_RE.findall(corpus_lower)}
    intel.contact_emails = [
        e for e in dict.fromkeys(x.strip().lower() for x in intel.contact_emails)
        if EMAIL_RE.fullmatch(e) and e in corpus_lower
    ]
    kept = []
    for person in intel.leadership:
        parts = person.name.lower().split()
        if len(parts) < 2 or parts[-1] not in corpus_lower:
            continue  # single names / names absent from the source
        if person.linkedin_url and normalize_linkedin(person.linkedin_url) not in corpus_li:
            person.linkedin_url = None
        person.role = _repair_role(person.role, context)
        kept.append(person)
    intel.leadership = kept
    return intel


def _confidence(intel: CompanyIntel, home_ok: bool) -> float:
    """Blend the LLM's self-estimate with an objective completeness score."""
    has_li = any(p.linkedin_url for p in intel.leadership)
    completeness = (0.3 * bool(intel.company_overview) + 0.2 * bool(intel.target_audience)
                    + 0.2 * bool(intel.contact_emails) + 0.2 * bool(intel.leadership) + 0.1 * has_li)
    score = 0.5 * intel.confidence_score + 0.5 * completeness
    return round(score if home_ok else min(score, 0.5), 2)


def _enrich_linkedin(intel: CompanyIntel, domain: str, search: TavilySearch) -> None:
    company = domain.split(".")[0]
    for person in [p for p in intel.leadership if not p.linkedin_url][:3]:
        person.linkedin_url = search.find_linkedin(person.name, company)


# ---------- public API ----------
def process_domain(raw: str, session: BrowserSession, llm: instructor.Instructor, settings: Settings,
                   search: TavilySearch | None = None) -> DomainResult:
    domain = normalize_domain(raw)
    result = DomainResult(domain=domain)
    start = time.time()
    try:
        pages = _crawl(domain, session, settings, result)
        result.pages_fetched = [p.final_url or p.url for p in pages]
        search_text = search.company_context(domain.split(".")[0]) if search else ""
        if not pages and not search_text:
            result.error = "no content retrieved (site unreachable/blocked and no search fallback)"
            return result
        context, corpus = _build_context(pages, search_text, settings)
        log.info("%s: %d pages, %d chars of context", domain, len(pages), len(context))

        intel, usage = extract_company_intel(llm, settings, domain, context)
        result.usage = usage
        intel = _ground(intel, context)
        if search:
            _enrich_linkedin(intel, domain, search)
        intel.confidence_score = _confidence(intel, home_ok=bool(pages))
        result.data = intel
        result.status = "ok" if pages else "partial"
    except Exception as exc:  # last line of defence: record and move on
        log.exception("%s failed", domain)
        result.error = f"{type(exc).__name__}: {str(exc)[:300]}"
    finally:
        result.elapsed_seconds = round(time.time() - start, 1)
    return result
