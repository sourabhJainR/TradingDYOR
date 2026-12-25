from datetime import datetime, timezone

import pytest

from tradingdyor.source_reliability import SourceReliabilityStore


def test_source_reliability_is_based_on_human_claim_adjudications_and_sample_aware(tmp_path):
    store = SourceReliabilityStore(tmp_path / "source.sqlite")
    try:
        for index in range(29):
            store.record(
                claim_id=f"claim-{index}",
                source_url=f"https://news.publisher.example/article/{index}",
                outcome="supported" if index < 20 else "contradicted",
                reviewer="independent-reviewer",
                adjudicated_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
        summary = store.summary()
        row = summary["sources"][0]
        assert row["status"] == "provisional"
        assert row["resolved_claims"] == 29
        assert row["uses_for_automatic_scoring"] is False
        duplicate = store.record(
            claim_id="claim-0", source_url="https://news.publisher.example/article/0",
            outcome="contradicted", reviewer="second-reviewer",
        )
        assert duplicate["recorded"] is False
    finally:
        store.close()


def test_source_reliability_requires_https_and_explicit_review(tmp_path):
    store = SourceReliabilityStore(tmp_path / "source.sqlite")
    try:
        with pytest.raises(ValueError):
            store.record(claim_id="x", source_url="http://publisher.example/story",
                         outcome="supported", reviewer="reviewer")
        with pytest.raises(ValueError):
            store.record(claim_id="x", source_url="https://publisher.example/story",
                         outcome="maybe", reviewer="reviewer")
        with pytest.raises(ValueError):
            store.record(claim_id="x", source_url="https://publisher.example/story",
                         outcome="supported", reviewer="")
    finally:
        store.close()


def test_source_reliability_uses_registrable_domains_not_subdomains(tmp_path):
    store = SourceReliabilityStore(tmp_path / "source.sqlite")
    try:
        row = store.record(
            claim_id="filing-1", source_url="https://investor.publisher.co.uk/filing",
            outcome="supported", reviewer="reviewer",
        )
        assert row["source_domain"] == "publisher.co.uk"
    finally:
        store.close()


def test_source_reliability_only_marks_thirty_resolved_claims_calibrated(tmp_path):
    store = SourceReliabilityStore(tmp_path / "source.sqlite")
    try:
        for index in range(30):
            store.record(
                claim_id=f"calibration-{index}",
                source_url=f"https://publisher.example/claim/{index}",
                outcome="supported" if index < 25 else "contradicted",
                reviewer="reviewer",
            )
        row = store.summary()["sources"][0]
        assert row["status"] == "calibrated"
        assert row["resolved_claims"] == 30
        assert row["uses_for_automatic_scoring"] is False
    finally:
        store.close()
