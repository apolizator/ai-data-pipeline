import httpx
import pytest

from pipeline.scraping.fetch import DisallowedByRobotsError, FetchError, PoliteFetcher

PAGE = "https://example.com/catalogue/page-1.html"


def make_fetcher(handler, delay=0.0, user_agent="ua-test"):
    """A PoliteFetcher over a mock transport; returns it with the list of recorded sleeps."""
    sleeps: list[float] = []
    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PoliteFetcher(user_agent, delay_seconds=delay, client=client, sleep=sleeps.append)
    return fetcher, sleeps


def test_retries_503_then_succeeds():
    answers = iter([503, 503, 200])

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(next(answers), text="ok")

    fetcher, sleeps = make_fetcher(handler)
    assert fetcher.get(PAGE) == "ok"
    assert sleeps == [1, 2]


def test_404_raises_without_retry():
    page_requests = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        page_requests.append(str(request.url))
        return httpx.Response(404)

    fetcher, sleeps = make_fetcher(handler)
    with pytest.raises(FetchError):
        fetcher.get(PAGE)
    assert len(page_requests) == 1 and sleeps == []


def test_robots_disallow_blocks_request():
    requested = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/")
        requested.append(str(request.url))
        return httpx.Response(200, text="secret")

    fetcher, _ = make_fetcher(handler)
    with pytest.raises(DisallowedByRobotsError):
        fetcher.get("https://example.com/private/x")
    assert requested == []


def test_delay_between_requests():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="ok")

    fetcher, sleeps = make_fetcher(handler, delay=1.5)
    fetcher.get(PAGE)
    fetcher.get("https://example.com/catalogue/page-2.html")
    assert sleeps == [1.5]


def test_sends_user_agent():
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="ok")

    fetcher, _ = make_fetcher(handler)
    fetcher.get(PAGE)
    assert seen and all(ua == "ua-test" for ua in seen)
