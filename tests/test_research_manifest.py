from tradingdyor.research_manifest import build_research_manifest, ResearchManifestStore


def _sample_manifest(nodes, articles):
    return build_research_manifest(
        "aaa",
        {"price": 10.0, "currency": "USD", "price_as_of": "2026-12-25T00:00:00Z",
         "retrieved_at": "2026-12-25T00:01:00Z"},
        nodes,
        {"articles": articles},
    )


def test_research_manifest_is_deterministic_under_reordered_claims_and_articles():
    nodes_a = {
        "news": {"status": "completed", "evidence_count": 2, "result": {"claims": [
            {"claim": "revenue", "value": "10", "source": "SEC", "url": "https://sec.gov/a"},
            {"claim": "margin", "value": "20%", "source": "IR", "url": "https://ir.example/a"},
        ]}}
    }
    nodes_b = {
        "news": {"status": "completed", "evidence_count": 2, "result": {"claims": list(reversed(nodes_a["news"]["result"]["claims"]))}}
    }
    articles = [{"story_id": "b", "title": "B", "url": "https://news.example/b"},
                {"story_id": "a", "title": "A", "url": "https://news.example/a"}]
    assert _sample_manifest(nodes_a, articles)["manifest_sha256"] == _sample_manifest(nodes_b, list(reversed(articles)))["manifest_sha256"]


def test_manifest_store_verifies_and_retrieves_immutable_payload(tmp_path):
    manifest = _sample_manifest({}, [])
    store = ResearchManifestStore(tmp_path / "manifest.sqlite")
    try:
        store.record(manifest)
        loaded = store.get(manifest["manifest_sha256"])
        assert loaded["payload"] == manifest["payload"]
        tampered = dict(manifest, payload={"ticker": "OTHER"})
        import pytest
        with pytest.raises(ValueError):
            store.record(tampered)
    finally:
        store.close()


def test_research_manifest_serializes_datetime_values_stably():
    from datetime import datetime, timezone
    manifest = build_research_manifest(
        "ABC",
        {"price": 10.0, "price_as_of": datetime(2026, 12, 25, tzinfo=timezone.utc)},
        {},
        {"articles": []},
    )
    assert manifest["payload"]["metrics"]["price_as_of"] == "2026-12-25T00:00:00+00:00"


def test_duplicate_and_reordered_provider_evidence_keeps_manifest_digest_stable():
    claim = {"claim": "revenue", "value": "10", "source": "SEC",
             "url": "https://sec.gov/a", "available_at": "2026-12-24T00:00:00Z"}
    article = {"story_id": "story-a", "event_id": "event-a", "title": "Acme revenue",
               "url": "https://news.example/a", "publisher_domains": ["news.example"],
               "source_providers": ["GDELT"], "source_urls": ["https://news.example/a"]}
    base = {"news": {"status": "completed", "evidence_count": 1,
                     "result": {"claims": [claim]}}}
    duplicated = {"news": {"status": "completed", "evidence_count": 4,
                           "result": {"claims": [claim, claim, claim, claim]}}}
    first = _sample_manifest(base, [article])
    second = _sample_manifest(duplicated, [article, article])
    assert first["manifest_sha256"] == second["manifest_sha256"]
