from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

# Approximate USD per 1M tokens (input, output). Editable estimates, override via .env.
DEFAULT_PRICES = {
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "gpt-4o-mini": (0.15, 0.60),
}


@dataclass(frozen=True)
class Settings:
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    price_in_per_m: float
    price_out_per_m: float
    tavily_api_key: str | None = None
    nav_timeout_ms: int = 25_000
    max_pages: int = 5  # homepage + up to 4 subpages
    max_chars_per_page: int = 7_000
    max_total_chars: int = 22_000


def load_settings() -> Settings:
    model = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile")
    default_in, default_out = DEFAULT_PRICES.get(model, (0.0, 0.0))
    return Settings(
        llm_api_key=os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY") or "",
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        llm_model=model,
        price_in_per_m=float(os.getenv("LLM_PRICE_IN_PER_M", default_in)),
        price_out_per_m=float(os.getenv("LLM_PRICE_OUT_PER_M", default_out)),
        tavily_api_key=os.getenv("TAVILY_API_KEY") or None,
    )
