from tradingdyor.source_verification import verify_article_source, verify_sources


class _Response:
    status_code = 200
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield self.content

    def close(self):
        pass


class _Session:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response(self.content)


def test_source_verification_hashes_article_text_without_retaining_body(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "_public_host", lambda _host: (True, None))
    body = ("<html><title>Issuer filing</title><article>" +
            "<p>" + ("Verified company disclosure and material financial information. " * 20) +
            "</p></article></html>").encode()
    session = _Session(body)
    result = verify_article_source("https://issuer.example/filing", session=session)
    assert result["status"] == "verified_content"
    assert len(result["content_hash"]) == 64
    assert result["body_retained"] is False
    assert "financial information" not in str(result)
    assert session.calls[0][1]["allow_redirects"] is False


def test_source_verification_rejects_non_https_and_redirects(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "_public_host", lambda _host: (True, None))
    assert verify_article_source("http://issuer.example/story")["status"] == "rejected"

    class Redirect(_Response):
        status_code = 302
        headers = {"Location": "https://private.example", "Content-Type": "text/html"}

    class RedirectSession:
        def get(self, *_args, **_kwargs):
            return Redirect(b"")

    result = verify_article_source("https://issuer.example/story", session=RedirectSession())
    assert result["status"] == "redirect_pending"


def test_verification_requires_two_independent_publisher_hosts(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "verify_article_source", lambda url, **_kwargs: {
        "url": url, "status": "verified_content" if "one" in url else "metadata_only"
    })
    result = verify_sources(["https://one.example/a", "https://two.example/b"])
    assert result["status"] == "insufficient_verification"
    assert result["independent_verified_domains"] == 1


def test_subdomains_of_one_publisher_do_not_count_as_independent(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "verify_article_source", lambda url, **_kwargs: {
        "url": url, "status": "verified_content"
    })
    result = verify_sources([
        "https://investor.publisher.co.uk/article",
        "https://filings.publisher.co.uk/report",
    ])
    assert result["independent_verified_domains"] == 1
    assert result["status"] == "insufficient_verification"


def test_syndicated_identical_article_text_does_not_count_as_two_sources(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "verify_article_source", lambda url, **_kwargs: {
        "url": url, "status": "verified_content", "content_hash": "same-digest"
    })
    result = verify_sources([
        "https://publisher-one.example/story",
        "https://publisher-two.example/story",
    ])
    assert result["independent_verified_domains"] == 2
    assert result["unique_verified_content_hashes"] == 1
    assert result["status"] == "insufficient_verification"


def test_two_verified_sources_require_distinct_content_hashes(monkeypatch):
    import tradingdyor.source_verification as module
    monkeypatch.setattr(module, "verify_article_source", lambda url, **_kwargs: {
        "url": url, "status": "verified_content",
        "content_hash": "hash-one" if "one" in url else "hash-two",
    })
    result = verify_sources([
        "https://publisher-one.example/article",
        "https://publisher-two.example/article",
    ])
    assert result["status"] == "verified"
    assert result["independent_verified_domains"] == 2
    assert result["unique_verified_content_hashes"] == 2
