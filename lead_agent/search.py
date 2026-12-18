"""Optional (bonus) web-search enrichment via Tavily: external context + founder LinkedIn lookup."""
from __future__ import annotations

import logging
import re

import httpx

from .cleaner import normalize_linkedin

log = logging.getLogger(__name__)
API_URL = "https://api.tavily.com/search"


class TavilySearch:
    def __init__(self, api_key: str, timeout: float = 15.0) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._timeout = timeout

    def _search(self, query: str, max_results: int = 5, include_domains: list[str] | None = None) -> list[dict]:
        body: dict = {"query": query, "max_results": max_results, "search_depth": "basic"}
        if include_domains:
            body["include_domains"] = include_domains
        try:
            r = httpx.post(API_URL, json=body, headers=self._headers, timeout=self._timeout)
            r.raise_for_status()
            return r.json().get("results", [])
        except (httpx.HTTPError, ValueError) as exc:  # never let search break the pipeline
            log.warning("search failed for %r: %s", query, exc)
            return []

    def company_context(self, company: str) -> str:
        results = self._search(f"{company} company founders CEO leadership team", max_results=5)
        return "\n".join(
            f"- {x.get('title', '')} ({x.get('url', '')}): {(x.get('content') or '')[:300]}" for x in results
        )

    def find_linkedin(self, name: str, company: str) -> str | None:
        """Return a canonical LinkedIn profile URL only if name tokens match the result."""
        tokens = [t for t in re.findall(r"[a-z]+", name.lower()) if len(t) > 1]
        if len(tokens) < 2:
            return None
        for res in self._search(f"{name} {company} LinkedIn", max_results=5, include_domains=["linkedin.com"]):
            url = res.get("url", "")
            if "linkedin.com/in/" not in url.lower():
                continue
            hay = f"{res.get('title', '')} {url}".lower()
            if tokens[0] in hay and tokens[-1] in hay:
                return "https://www." + normalize_linkedin(url)
        return None
