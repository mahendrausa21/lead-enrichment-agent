"""CLI entrypoint: python main.py [--domains a.com b.com] [--output output.json] [--csv output.csv]"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from pathlib import Path

from lead_agent.browser import BrowserSession
from lead_agent.config import load_settings
from lead_agent.extractor import build_client, check_model
from lead_agent.models import DomainResult
from lead_agent.pipeline import process_domain
from lead_agent.search import TavilySearch

DEFAULT_DOMAINS = ["postman.com", "supabase.com", "vapi.ai"]


def write_csv(path: Path, results: list[DomainResult]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["domain", "status", "overview", "audience", "emails", "leadership",
                    "confidence", "total_tokens", "cost_usd", "error"])
        for r in results:
            d = r.data
            w.writerow([
                r.domain, r.status, d.company_overview if d else "", d.target_audience if d else "",
                "; ".join(d.contact_emails) if d else "",
                "; ".join(f"{p.name} ({p.role or 'n/a'}) {p.linkedin_url or ''}".strip() for p in d.leadership) if d else "",
                d.confidence_score if d else "", r.usage.total_tokens, r.usage.estimated_cost_usd, r.error or "",
            ])


def main() -> int:
    ap = argparse.ArgumentParser(description="Autonomous lead enrichment agent")
    ap.add_argument("--domains", nargs="+", default=None, help="company domains (default: the 3 test targets)")
    ap.add_argument("--input", type=Path, help="text file with one domain per line")
    ap.add_argument("--output", type=Path, default=Path("output.json"))
    ap.add_argument("--csv", type=Path, help="also write a flattened CSV")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    domains = args.domains or []
    if args.input:
        domains += [l.strip() for l in args.input.read_text().splitlines() if l.strip() and not l.startswith("#")]
    domains = domains or DEFAULT_DOMAINS

    settings = load_settings()
    if not settings.llm_api_key:
        print("Missing LLM_API_KEY. Copy .env.example to .env and fill it in.", file=sys.stderr)
        return 2
    if (err := check_model(settings)):
        print(err, file=sys.stderr)
        return 2
    llm = build_client(settings)
    search = TavilySearch(settings.tavily_api_key) if settings.tavily_api_key else None
    logging.info("model=%s search=%s domains=%s", settings.llm_model, "on" if search else "off", domains)

    results: list[DomainResult] = []
    with BrowserSession(headless=not args.headed, timeout_ms=settings.nav_timeout_ms) as session:
        for d in domains:
            res = process_domain(d, session, llm, settings, search)
            results.append(res)
            logging.info("%s -> %s (%.1fs, %d tokens, $%.5f)", res.domain, res.status,
                         res.elapsed_seconds, res.usage.total_tokens, res.usage.estimated_cost_usd)

    args.output.write_text(
        json.dumps([r.model_dump() for r in results], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    if args.csv:
        write_csv(args.csv, results)

    print(f"\n{'domain':<18}{'status':<9}{'conf':<6}{'tokens':<9}{'cost($)':<10}")
    for r in results:
        conf = f"{r.data.confidence_score:.2f}" if r.data else "-"
        print(f"{r.domain:<18}{r.status:<9}{conf:<6}{r.usage.total_tokens:<9}{r.usage.estimated_cost_usd:<10.5f}")
    total = sum(r.usage.estimated_cost_usd for r in results)
    print(f"\nTotal estimated cost: ${total:.5f}  |  output written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
