"""Pick the most useful same-site subpages (about/team/contact/pricing...) to crawl."""
from __future__ import annotations

import re
from urllib.parse import urlparse

KEYWORD_WEIGHTS = {
    "about": 10, "team": 10, "leadership": 10, "founders": 9, "company": 8, "people": 7,
    "contact": 8, "pricing": 6, "mission": 4, "who-we-are": 8,
}
PENALTY_PARTS = ("blog", "docs", "login", "signin", "signup", "privacy", "terms", "legal",
                 "cookie", "careers", "jobs", "press", "news", "changelog", "api", "status")
FALLBACK_PATHS = ("/about", "/team", "/company", "/contact", "/pricing")


def host_key(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


def _matches(keyword: str, seg: str) -> bool:
    parts = set(re.split(r"[-_]", seg))
    return keyword == seg or keyword in parts or ("-" in keyword and keyword in seg)


def score_path(path: str) -> int:
    segments = [s for s in re.split(r"/+", path.lower()) if s]
    if not segments or len(segments) > 2:
        return 0
    if any(p in seg for seg in segments for p in PENALTY_PARTS):
        return 0
    best = max((w for seg in segments for k, w in KEYWORD_WEIGHTS.items() if _matches(k, seg)), default=0)
    return best - (len(segments) - 1) if best else 0


def pick_subpages(base_url: str, links: list[tuple[str, str]], limit: int = 4) -> list[str]:
    """Rank same-host links by keyword score; pad with common fallback paths."""
    base = host_key(base_url)
    scores: dict[str, int] = {}
    for url, text in links:
        p = urlparse(url)
        if p.scheme not in ("http", "https") or host_key(url) != base:
            continue
        key = f"{p.scheme}://{p.netloc}{p.path.rstrip('/')}"
        s = score_path(p.path) or (3 if score_path("/" + re.sub(r"\W+", "-", text.lower())) else 0)
        if s:
            scores[key] = max(scores.get(key, 0), s)
    root = urlparse(base_url)
    home = f"{root.scheme}://{root.netloc}"
    chosen = [u for u, _ in sorted(scores.items(), key=lambda kv: -kv[1]) if u.rstrip("/") != home][:limit]
    for path in FALLBACK_PATHS:  # probe common pages even if not linked in the homepage markup
        if len(chosen) >= limit:
            break
        candidate = home + path
        if candidate not in chosen:
            chosen.append(candidate)
    return chosen[:limit]
