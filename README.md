# Autonomous Lead Enrichment Agent

Takes company domains → crawls their public site with a **headless browser** → compresses pages to clean text →
uses an **LLM with strict Pydantic output** to extract company intelligence → writes `output.json` (and optional CSV).

```
domain ─▶ Playwright (homepage + best subpages) ─▶ cleaner (HTML→compact markdown + email/LinkedIn signals)
       ─▶ [optional Tavily search] ─▶ LLM (instructor + Pydantic) ─▶ grounding check ─▶ confidence + cost ─▶ JSON/CSV
```

## Extracted fields
| Field | Notes |
|---|---|
| `company_overview` | 2-sentence summary |
| `target_audience` | ICP |
| `contact_emails` | only addresses that literally appear in the fetched content |
| `leadership[]` | name, role, `linkedin_url` (website first, Tavily search as fallback) |
| `confidence_score` | 0.0–1.0, blend of LLM self-estimate and an objective completeness score |
| `usage` | prompt/completion tokens + estimated USD cost per domain |

## Setup
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env                                    # then add your key
```
`.env` (any OpenAI-compatible provider; default is Groq's free tier):
```
LLM_API_KEY=...
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-120b
TAVILY_API_KEY=            # optional: enables LinkedIn search fallback
```
Works with OpenAI (`gpt-4o-mini`) or local Ollama (`http://localhost:11434/v1`) by changing the three variables.

## Run
```bash
python main.py                                   # the 3 test domains (postman.com, supabase.com, vapi.ai)
python main.py --domains stripe.com linear.app --output out.json --csv out.csv
python main.py --input domains.txt --headed -v   # file input, visible browser, debug logs
pytest -q                                        # offline unit tests (no network/LLM needed)
```

## Design decisions
- **Agent & scraping** – one Chromium instance, one isolated context per domain. JS-rendered pages are handled by waiting for
  `domcontentloaded` + a short `networkidle`, then scrolling to trigger lazy sections. Images/fonts/media are blocked for speed.
  Subpages are discovered by scoring same-host homepage links (`/about`, `/team`, `/company`, `/contact`, `/pricing`…),
  with fallback probing of common paths when they aren't linked.
- **Token optimisation** – raw HTML never reaches the LLM. `<script>/<style>/<svg>/<nav>/<header>/<form>` and hidden elements are
  stripped, the page is converted to markdown, duplicate lines are dropped, and each page/total is char-capped. Emails and
  LinkedIn links are harvested from the *raw* HTML first (footers/`mailto:` hold them) and passed as a compact `SIGNALS` block.
- **Structured output** – `instructor` + Pydantic models (`CompanyIntel`); schema violations are re-asked automatically.
- **Anti-hallucination** – after extraction, emails, LinkedIn URLs and person names are verified against the source text; anything
  unsupported is dropped.
- **Resilience** – every fetch returns a result object instead of raising (404, timeout, bot challenge, browser errors);
  homepage falls back `https → www → http`; retries with backoff for transient failures and LLM rate limits;
  `process_domain` has a final catch-all so one failing site never stops the batch. Failed domains appear in the output with
  `status`/`error`/`warnings`.
- **Bonus** – Tavily search for founder LinkedIn URLs, and per-domain token/cost tracking (prices in `lead_agent/config.py`
  are editable estimates; override with `LLM_PRICE_IN_PER_M` / `LLM_PRICE_OUT_PER_M`).

## Project layout
```
main.py                 CLI
lead_agent/
  config.py             env + settings          browser.py   Playwright session, retries, bot detection
  models.py             Pydantic schemas        cleaner.py   HTML → markdown, signal extraction
  discovery.py          subpage selection       extractor.py LLM call (structured output, backoff)
  search.py             Tavily (optional)       pipeline.py  orchestration, grounding, confidence
  costs.py              token → USD
tests/test_offline.py
```

## Limitations
- Heavy anti-bot sites (Cloudflare challenges) are detected and reported, not bypassed.
- Leadership is only as good as what's public on the site/search results; confidence reflects that.
- LLM output varies slightly between runs (titles, occasional wording slips); the committed output.json is one real run.
- Single-threaded by design for clarity and to respect rate limits; domains could be parallelised with a worker pool.
