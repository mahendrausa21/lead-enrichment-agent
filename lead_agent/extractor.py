"""LLM extraction with strict Pydantic structured output (via instructor)."""
from __future__ import annotations

import logging
import time

import instructor
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

from .config import Settings
from .costs import estimate_usage
from .models import CompanyIntel, UsageStats

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a B2B lead-research analyst. You receive cleaned text scraped from a company's website
(plus optional search snippets). Extract structured intelligence.

Rules:
- Use ONLY the provided context. Never invent facts, emails, names or URLs. If something is absent, leave it empty.
- company_overview: exactly 2 sentences describing what the company does. Copy product terms exactly; do not
  alter or misspell words from the source.
- target_audience: who the product is built for (the ICP), in one short phrase. It must be consistent with
  company_overview (e.g. if the overview says developer-centric, the audience should name developers).
- contact_emails: only addresses that appear verbatim in the context.
- leadership: only people who WORK AT this company (founders, executives, named team members), with a role stated
  at THIS company and a full first and last name. Never include customers, testimonial authors, quoted users,
  investors, or people at other companies. If the pages only show customer quotes, return an empty list.
  For each person use their primary executive or functional title (e.g. Co-founder & CTO, Head of Product) rather
  than community, advisory, ambassador or council roles. Include linkedin_url only if it appears verbatim
  in the context (a "SIGNALS" LinkedIn link next to the person's name, or a search result).
- confidence_score: 0.9+ only if every field is well supported; lower it for missing emails/leadership,
  thin pages, or blocked/failed pages."""


def build_client(settings: Settings) -> instructor.Instructor:
    raw = OpenAI(api_key=settings.llm_api_key or "none", base_url=settings.llm_base_url, timeout=60)
    return instructor.from_openai(raw, mode=instructor.Mode.JSON)


def check_model(settings: Settings) -> str | None:
    """Return an error message if the model/key is unusable, else None."""
    from openai import AuthenticationError

    try:
        ids = {
            m.id
            for m in OpenAI(
                api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=20
            ).models.list()
        }
    except AuthenticationError:
        return "LLM_API_KEY was rejected."
    except Exception:
        return None  # provider doesn't support the check; let the real call decide
    if ids and settings.llm_model not in ids:
        sample = ", ".join(sorted(ids)[:15])
        return f"Model '{settings.llm_model}' is not available for this key. Available: {sample}"
    return None


def extract_company_intel(
    client: instructor.Instructor, settings: Settings, domain: str, context: str, attempts: int = 3
) -> tuple[CompanyIntel, UsageStats]:
    """Call the LLM; back off on rate limits / transient network errors; validation retries via instructor."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Company domain: {domain}\n\n{context}"},
    ]
    for attempt in range(1, attempts + 1):
        try:
            intel, completion = client.chat.completions.create_with_completion(
                model=settings.llm_model,
                response_model=CompanyIntel,
                messages=messages,
                temperature=0,
                seed=42,
                max_retries=2,  # re-asks the model with the validation error on schema violations
            )
            usage = completion.usage
            return intel, estimate_usage(
                settings,
                getattr(usage, "prompt_tokens", 0) or 0,
                getattr(usage, "completion_tokens", 0) or 0,
            )
        except (RateLimitError, APIConnectionError, APITimeoutError) as exc:
            if attempt == attempts:
                raise
            delay = 2 ** attempt * 2
            log.warning("LLM transient error (%s); retry %d/%d in %ds", type(exc).__name__, attempt, attempts, delay)
            time.sleep(delay)
    raise RuntimeError("unreachable")
    

