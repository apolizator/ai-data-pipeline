"""A polite HTTP fetcher: robots.txt, a delay between requests, retries with backoff."""

import time
from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx


class FetchError(RuntimeError):
    """A page could not be fetched."""


class DisallowedByRobotsError(FetchError):
    """robots.txt does not allow this URL."""


class Fetcher(Protocol):
    def get(self, url: str) -> str: ...


def _is_retryable(status: int) -> bool:
    return status == 429 or status >= 500


class PoliteFetcher:
    def __init__(
        self,
        user_agent: str,
        delay_seconds: float = 1.0,
        max_retries: int = 3,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.user_agent = user_agent
        self.delay_seconds = delay_seconds
        self.max_retries = max_retries
        self._client = client or httpx.Client(timeout=30)
        self._sleep = sleep
        self._robots: dict[str, RobotFileParser | bool] = {}
        self._has_fetched = False

    def get(self, url: str) -> str:
        if not self._allowed(url):
            raise DisallowedByRobotsError(f"robots.txt disallows {url}")
        if self._has_fetched and self.delay_seconds > 0:
            self._sleep(self.delay_seconds)
        self._has_fetched = True
        return self._get_with_retries(url)

    def _get_with_retries(self, url: str) -> str:
        for attempt in range(self.max_retries + 1):
            try:
                response = self._request(url)
            except httpx.TransportError as exc:
                problem = f"network error: {exc}"
            else:
                if response.is_success:
                    return response.text
                if not _is_retryable(response.status_code):
                    raise FetchError(f"HTTP {response.status_code} for {url}")
                problem = f"HTTP {response.status_code}"
            if attempt == self.max_retries:
                raise FetchError(f"{problem} for {url} after {self.max_retries} retries")
            self._sleep(2**attempt)
        raise AssertionError("unreachable")

    def _request(self, url: str) -> httpx.Response:
        return self._client.get(url, headers={"User-Agent": self.user_agent}, follow_redirects=True)

    def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        rules = self._robots[origin]
        if isinstance(rules, bool):
            return rules
        return rules.can_fetch(self.user_agent, url)

    def _load_robots(self, origin: str) -> RobotFileParser | bool:
        """Parsed rules, True when there is no robots.txt, False when it can't be read."""
        try:
            response = self._request(f"{origin}/robots.txt")
        except httpx.TransportError:
            return False
        if 400 <= response.status_code < 500:
            return True
        if not response.is_success:
            return False
        parser = RobotFileParser()
        parser.parse(response.text.splitlines())
        return parser
