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
