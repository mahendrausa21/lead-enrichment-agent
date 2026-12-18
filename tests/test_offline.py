"""Offline tests: no network, browser or LLM required."""
from lead_agent.cleaner import extract_links, extract_signals, html_to_markdown, normalize_linkedin
from lead_agent.discovery import pick_subpages, score_path
from lead_agent.models import CompanyIntel, TeamMember
from lead_agent.pipeline import _confidence, _ground, _repair_role, normalize_domain

HTML = """<html><head><style>.x{}</style><script>var a=1</script></head><body>
<nav><a href="/about">About</a></nav>
<main><h1>Acme</h1><p>We build rockets for developers.</p><svg><path d="M0"/></svg>
<p>Jane Doe, CEO</p><p>Jane Doe, CEO</p></main>
<footer><a href="mailto:hello@acme.com">Mail</a><a href="https://www.linkedin.com/in/janedoe/?x=1">in</a>
<a href="/blog/post">Blog</a><a href="/team">Team</a><a href="https://other.com/about">x</a></footer></body></html>"""


def test_cleaner_strips_noise_and_dedupes():
    md = html_to_markdown(HTML)
    assert "rockets" in md and "var a" not in md and "<svg" not in md
    assert md.count("Jane Doe, CEO") == 1


def test_signals():
    s = extract_signals(HTML)
    assert s.emails == ["hello@acme.com"]
    assert "https://www.linkedin.com/in/janedoe" in s.linkedin


def test_discovery_same_host_and_scoring():
    links = extract_links(HTML, "https://acme.com")
    picks = pick_subpages("https://acme.com", links, limit=4)
    assert "https://acme.com/team" in picks and "https://acme.com/about" in picks
    assert not any("other.com" in p or "/blog" in p for p in picks)
    assert score_path("/blog/about-us") == 0 and score_path("/team") > 0


def test_grounding_drops_hallucinations():
    intel = CompanyIntel(
        company_overview="Acme builds rockets. They sell to developers.", target_audience="Developers",
        contact_emails=["hello@acme.com", "fake@acme.com"],
        leadership=[TeamMember(name="Jane Doe", role="CEO", linkedin_url="https://linkedin.com/in/janedoe"),
                    TeamMember(name="Ghost Person", role="CTO")],
        confidence_score=0.9)
    corpus = "emails: hello@acme.com  jane doe ceo https://www.linkedin.com/in/janedoe".lower()
    out = _ground(intel, corpus)
    assert out.contact_emails == ["hello@acme.com"]
    assert [p.name for p in out.leadership] == ["Jane Doe"] and out.leadership[0].linkedin_url
    assert _confidence(out, home_ok=False) <= 0.5


def test_repair_truncated_role():
    ctx = "Inian Parameshwaran, Head of Product. Chase, Head of Elixir Development"
    assert _repair_role("Head of Produ", ctx) == "Head of Product"
    assert _repair_role("Head of Product", ctx) == "Head of Product"
    assert _repair_role("Head of Elixir Dev", ctx) == "Head of Elixir Development"
    assert _repair_role("Co-founder & CEO", "Co-founder & CEOCo-founder & CTO") == "Co-founder & CEO"


def test_misc():
    assert normalize_domain("https://www.Postman.com/pricing") == "postman.com"
    assert normalize_linkedin("https://uk.linkedin.com/in/Jane-Doe/?a=1") == "linkedin.com/in/jane-doe"
    assert TeamMember(name="A B", linkedin_url="https://twitter.com/x").linkedin_url is None
