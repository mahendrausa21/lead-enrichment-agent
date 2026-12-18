from __future__ import annotations

from .config import Settings
from .models import UsageStats


def estimate_usage(settings: Settings, prompt_tokens: int, completion_tokens: int) -> UsageStats:
    cost = prompt_tokens / 1e6 * settings.price_in_per_m + completion_tokens / 1e6 * settings.price_out_per_m
    return UsageStats(
        model=settings.llm_model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        estimated_cost_usd=round(cost, 6),
    )
