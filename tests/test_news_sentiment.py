from __future__ import annotations

from tradingdyor.news_sentiment import fetch_company_news


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _Session:
    def __init__(self, payload=None, error=None):
        self.payload = payload or {}
        self.error = error
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, params, timeout))
        if self.error:
            raise self.error
        return _Response(self.payload)


def test_news_preserves_source_times_and_deduplicates_syndicated_titles():
    session = _Session({
        "articles": [
            {"title": "Acme announces quarterly earnings", "url": "https://a.example/story",
             "domain": "a.example", "seendate": "20261030T120000Z", "tone": 2.5},
            {"title": "Acme announces quarterly earnings", "url": "https://b.example/story",
             "domain": "b.example", "seendate": "20261030T121000Z", "tone": 3.0},
            {"title": "Acme faces antitrust investigation", "url": "https://c.example/story",
             "domain": "c.example", "seendate": "20261030T130000Z", "tone": -4.0},
        ]
    })
    result = fetch_company_news("ACME", "Acme Corp", session=session, include_google_news=False)

    assert result["status"] == "available"
    assert result["article_count"] == 2
    syndicated = next(x for x in result["articles"] if "earnings" in x["title"])
    assert syndicated["duplicate_count"] == 2
    assert syndicated["publisher_count"] == 2
    assert syndicated["seen_at"] == "2026-10-30T12:00:00+00:00"
    assert syndicated["publish_time"] is None
    assert syndicated["event_type"] == "earnings"
    assert result["sentiment"]["status"] == "unscored"
    assert session.calls[0][2] <= 8.0
    assert session.calls[0][1]["timespan"] == "7d"


def test_sentiment_requires_independent_sample_and_publisher_coverage():
    articles = [
        {"tone": float(i), "publisher": f"publisher-{i % 3}"}
        for i in range(6)
    ]
    session = _Session({"articles": [
        {"title": f"Acme update {i}", "url": f"https://p{i % 3}.example/{i}",
         "domain": f"p{i % 3}.example", "seendate": "20261030T120000Z",
         "tone": float(i - 3)}
        for i in range(6)
    ]})
    result = fetch_company_news("ACME", session=session, include_google_news=False)
    assert result["sentiment"]["status"] == "scored"
    assert result["sentiment"]["sample_count"] == 6
    assert result["sentiment"]["publisher_count"] == 3
    assert -3.0 <= result["sentiment"]["score"] <= 3.0
    assert 0.0 < result["sentiment"]["confidence"] <= 1.0


def test_news_provider_failure_is_explicit_partial_result():
    result = fetch_company_news("ACME", session=_Session(error=TimeoutError("private detail")), include_google_news=False)

    assert result["status"] == "unavailable"
    assert result["articles"] == []
    assert result["sentiment"]["status"] == "unscored"
    assert result["providers"][0]["error_type"] == "TimeoutError"
    assert "private detail" not in str(result)


def test_news_rejects_bad_ticker_and_timespan():
    import pytest

    with pytest.raises(ValueError):
        fetch_company_news("ACME/SECRET", include_google_news=False)
    with pytest.raises(ValueError):
        fetch_company_news("ACME", timespan="90d", include_google_news=False)


class _RssResponse:
    def __init__(self, xml):
        self.content = xml.encode("utf-8")

    def raise_for_status(self):
        return None


class _RssSession:
    def __init__(self, xml=None, error=None):
        self.xml = xml or "<rss><channel /></rss>"
        self.error = error
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, params, timeout))
        if self.error:
            raise self.error
        return _RssResponse(self.xml)


def test_google_news_rss_preserves_publication_time_and_india_market():
    rss = _RssSession("""<rss><channel><item>
      <title>Reliance announces quarterly earnings</title>
      <link>https://news.google.com/rss/articles/example</link>
      <pubDate>Fri, 30 Oct 2026 12:00:00 GMT</pubDate>
      <source url="https://www.publisher.example/">Publisher One</source>
    </item></channel></rss>""")
    result = fetch_company_news(
        "RELIANCE.NS", market="INDIA", include_gdelt=False, rss_session=rss,
    )

    assert result["status"] == "available"
    article = result["articles"][0]
    assert article["publish_time"] == "2026-10-30T12:00:00+00:00"
    assert article["seen_at"] is None
    assert article["publisher_domains"] == ["publisher.example"]
    assert result["sentiment"]["status"] == "unscored"
    assert rss.calls[0][1]["gl"] == "IN"
    assert rss.calls[0][1]["ceid"] == "IN:en"
    assert rss.calls[0][1]["hl"] == "en-IN"
    assert "RELIANCE.NS" in rss.calls[0][1]["q"]
    assert rss.calls[0][2] <= 8.0


def test_gdelt_failure_keeps_google_news_partial_result():
    rss = _RssSession("""<rss><channel><item>
      <title>Acme wins major contract</title>
      <link>https://news.google.com/rss/articles/contract</link>
      <pubDate>Fri, 30 Oct 2026 12:00:00 GMT</pubDate>
      <source url="https://publisher.example/">Publisher</source>
    </item></channel></rss>""")
    result = fetch_company_news(
        "ACME", session=_Session(error=TimeoutError("private detail")),
        rss_session=rss,
    )

    assert result["status"] == "partial"
    assert result["article_count"] == 1
    assert result["sentiment"]["status"] == "unscored"
    assert {x["name"]: x["status"] for x in result["providers"]} == {
        "GDELT": "unavailable", "Google News RSS": "available",
    }


def test_cross_source_story_dedup_preserves_both_publishers_and_providers():
    gdelt = _Session({"articles": [{
        "title": "Acme announces quarterly earnings",
        "url": "https://a.example/story",
        "domain": "a.example",
        "seendate": "20261030T120000Z",
        "tone": 2.5,
    }]})
    rss = _RssSession("""<rss><channel><item>
      <title>Acme announces quarterly earnings</title>
      <link>https://news.google.com/rss/articles/earnings</link>
      <pubDate>Fri, 30 Oct 2026 12:00:00 GMT</pubDate>
      <source url="https://b.example/">Publisher B</source>
    </item></channel></rss>""")
    result = fetch_company_news("ACME", session=gdelt, rss_session=rss)

    assert result["article_count"] == 1
    article = result["articles"][0]
    assert article["duplicate_count"] == 2
    assert article["publisher_count"] == 2
    assert article["source_providers"] == ["GDELT", "Google News RSS"]
    assert article["tone"] == 2.5
    assert article["publish_time"] == "2026-10-30T12:00:00+00:00"
    assert result["sentiment"]["sample_count"] == 1
    assert result["sentiment"]["status"] == "unscored"


def test_both_news_sources_unavailable_is_not_a_success():
    result = fetch_company_news(
        "ACME",
        session=_Session(error=TimeoutError("private")),
        rss_session=_RssSession(error=TimeoutError("private")),
    )
    assert result["status"] == "unavailable"
    assert result["articles"] == []
    assert all(x["status"] == "unavailable" for x in result["providers"])


def test_oversized_google_news_response_fails_closed():
    class LargeResponse:
        content = b"x" * 1_000_001

        def raise_for_status(self):
            return None

    class LargeSession:
        def get(self, *_args, **_kwargs):
            return LargeResponse()

    result = fetch_company_news("ACME", include_gdelt=False, rss_session=LargeSession())
    assert result["status"] == "unavailable"
    assert result["providers"][0]["error_type"] == "ValueError"
    assert result["articles"] == []



def test_news_articles_expose_independent_provenance_and_event_context():
    session = _Session({"articles": [{
        "title": "Acme faces antitrust investigation",
        "url": "https://regulator.example/story",
        "domain": "regulator.example",
        "seendate": "20261030T130000Z",
        "tone": -4.0,
    }]})
    result = fetch_company_news("ACME", session=session, include_google_news=False)
    article = result["articles"][0]
    assert article["published_at"] is None
    assert article["observed_at"] == "2026-10-30T13:00:00+00:00"
    assert article["available_at"] == article["observed_at"]
    assert article["retrieved_at"] == result["retrieved_at"]
    assert len(article["content_hash"]) == 64
    assert article["extraction_version"] == "news-v2"
    assert article["event_id"]
    assert article["severity"] == "high"
    assert "legal_liabilities" in article["affected_metrics"]
    assert article["thesis_impacts"]



def test_sentiment_exposes_publisher_disagreement_without_overstating_confidence():
    session = _Session({"articles": [
        {"title": f"Acme result {i}", "url": f"https://p{i % 3}.example/{i}",
         "domain": f"p{i % 3}.example", "seendate": f"20261030T12{i:02d}00Z",
         "tone": 15.0 if i % 3 == 0 else -5.0 if i % 3 == 1 else 0.0}
        for i in range(9)
    ]})
    sentiment = fetch_company_news("ACME", session=session, include_google_news=False)["sentiment"]
    assert sentiment["status"] == "scored"
    assert sentiment["publisher_disagreement"] == "high"
    assert sentiment["publisher_tone_range"] >= 10


def test_repeated_headline_on_different_dates_remains_distinct_developments():
    session = _Session({"articles": [
        {"title": "Acme announces quarterly earnings", "url": "https://a.example/first",
         "domain": "a.example", "seendate": "20261224T120000Z", "tone": 1.0},
        {"title": "Acme announces quarterly earnings", "url": "https://a.example/second",
         "domain": "a.example", "seendate": "20261225T120000Z", "tone": -1.0},
    ]})
    result = fetch_company_news("ACME", session=session, include_google_news=False)
    assert result["article_count"] == 2
    assert len({row["story_id"] for row in result["articles"]}) == 2
    assert len({row["event_id"] for row in result["articles"]}) == 2


def test_distinct_stories_are_grouped_under_company_event_without_collapsing():
    session = _Session({"articles": [
        {"title": "Acme announces quarterly earnings guidance", "url": "https://a.example/one",
         "domain": "a.example", "seendate": "20261224T120000Z", "tone": 1.0},
        {"title": "Acme reports quarterly earnings beat", "url": "https://b.example/two",
         "domain": "b.example", "seendate": "20261224T130000Z", "tone": -1.0},
    ]})
    result = fetch_company_news("ACME", session=session, include_google_news=False)
    assert result["article_count"] == 2
    assert len({row["story_id"] for row in result["articles"]}) == 2
    assert len({row["event_id"] for row in result["articles"]}) == 1
    assert result["event_groups"][0]["story_count"] == 2


def test_news_http_429_and_5xx_are_explicit_provider_failures():
    import requests
    from tradingdyor.news_sentiment import _fetch_gdelt

    class RateLimited:
        def get(self, *_args, **_kwargs):
            class Response:
                def raise_for_status(self):
                    raise requests.HTTPError("HTTP 429")
            return Response()

    class ServerError:
        def get(self, *_args, **_kwargs):
            class Response:
                def raise_for_status(self):
                    raise requests.HTTPError("HTTP 503")
            return Response()

    rate_limited = _fetch_gdelt("ACME", "7d", 5, 2.0, RateLimited(), "ACME")
    server_error = _fetch_gdelt("ACME", "7d", 5, 2.0, ServerError(), "ACME")
    assert rate_limited["status"] == "unavailable"
    assert rate_limited["error"] == "HTTPError"
    assert server_error["status"] == "unavailable"
    assert server_error["error"] == "HTTPError"
