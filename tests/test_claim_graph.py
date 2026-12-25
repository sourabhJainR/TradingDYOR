from tradingdyor.claim_graph import ClaimGraph


def test_claim_graph_provenance_and_resolution():
    graph=ClaimGraph()
    graph.add_claim("guidance", "up", "SEC", "https://sec.example", "2026-09-25", "2026-09-25", 0.9, 0.9)
    graph.add_claim("guidance", "flat", "Aggregator", "https://agg.example", "2026-09-25", "2026-09-25", 0.9, 0.9)
    result=graph.snapshot()
    assert result["evidence"]["count"] == 2
    assert result["reconciled"][0]["value"] == "up"
    assert result["reconciled"][0]["status"] == "resolved-primary"


def test_primary_tier_conflict_stays_contested():
    graph=ClaimGraph()
    graph.add_claim("guidance", "up", "SEC", confidence=0.9)
    graph.add_claim("guidance", "flat", "SEC", confidence=0.8)
    assert graph.reconcile()[0]["status"] == "contested"


def test_claim_reconciliation_retains_source_urls_and_source_timestamps():
    graph = ClaimGraph()
    graph.add_claim(
        "revenue", "10", "SEC", url="https://sec.gov/filing",
        available_at="2026-12-24T00:00:00+00:00",
    )
    graph.add_claim(
        "revenue", "12", "SEC", url="https://sec.gov/amendment",
        available_at="2026-12-25T00:00:00+00:00",
    )
    row = graph.reconcile()[0]
    assert row["status"] == "contested"
    assert {source["url"] for source in row["evidence_sources"]} == {
        "https://sec.gov/filing", "https://sec.gov/amendment"
    }
    assert all(source["available_at"] for source in row["evidence_sources"])


def test_duplicate_claim_evidence_is_idempotent():
    graph = ClaimGraph()
    first = graph.add_claim(
        "revenue", "10", "SEC", url="https://sec.gov/filing",
        available_at="2026-12-24T00:00:00+00:00",
    )
    second = graph.add_claim(
        "revenue", "10", "SEC", url="https://sec.gov/filing",
        available_at="2026-12-24T00:00:00+00:00",
    )
    assert first.id == second.id
    assert len(graph.claims) == 1
    assert len(graph.reconcile()[0]["evidence_sources"]) == 1


def test_claim_reconciliation_order_is_independent_of_provider_result_order():
    first = ClaimGraph()
    second = ClaimGraph()
    claims = [
        ("revenue", "10", "SEC", "https://sec.gov/a"),
        ("margin", "20%", "Issuer", "https://issuer.example/a"),
    ]
    for text, value, source, url in claims:
        first.add_claim(text, value, source, url=url, available_at="2026-12-24T00:00:00Z")
    for text, value, source, url in reversed(claims):
        second.add_claim(text, value, source, url=url, available_at="2026-12-24T00:00:00Z")
    assert first.reconcile() == second.reconcile()
