from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class TeamMember(BaseModel):
    name: str = Field(description="Full name of a real person named in the context.")
    role: str | None = Field(default=None, description="Job title, e.g. 'Co-founder & CEO'.")
    linkedin_url: str | None = Field(
        default=None,
        description="Personal LinkedIn URL (linkedin.com/in/...) ONLY if it appears in the context.",
    )

    @field_validator("linkedin_url")
    @classmethod
    def _only_profile_urls(cls, v: str | None) -> str | None:
        return v if v and "linkedin.com/in/" in v.lower() else None


class CompanyIntel(BaseModel):
    """Structured lead intelligence extracted by the LLM."""

    company_overview: str = Field(
        min_length=20,
        description="Concise summary of what the company does, in exactly 2 sentences.",
    )
    target_audience: str = Field(
        description="Ideal customer profile: who the product is built for, e.g. 'Developers building backend apps'."
    )
    contact_emails: list[str] = Field(
        default_factory=list,
        description="Public emails copied verbatim from the context (contact@, sales@, support@...). Never invent.",
    )
    leadership: list[TeamMember] = Field(
        default_factory=list,
        description="Founders / executives / team members explicitly named in the context.",
    )
    confidence_score: float = Field(
        ge=0.0,
        le=1.0,
        description="Your estimate (0.0-1.0) of how complete and well-supported the extraction is.",
    )


class UsageStats(BaseModel):
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class DomainResult(BaseModel):
    domain: str
    status: Literal["ok", "partial", "failed"] = "failed"
    pages_fetched: list[str] = Field(default_factory=list)
    data: CompanyIntel | None = None
    usage: UsageStats = Field(default_factory=UsageStats)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    elapsed_seconds: float = 0.0
