"""Polite JSON requests: a time limit, a few retries, and a gap between calls to one site."""

import time
import zlib
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx2

ATTEMPTS = 3
GAP_SECONDS = 1.0
MAX_WAIT_SECONDS = 30.0
MAX_BYTES = 30_000_000
# Generic on purpose: it says what this is without identifying you.
HEADERS = {"User-Agent": "personal-job-search/1.0", "Accept": "application/json"}


NOT_CHANGED = object()


class SourceError(Exception):
    """A source could not be used. The message is safe to show the user."""


class NoSuchBoard(SourceError):
    """The address does not exist."""


class JobClient:
    def __init__(
        self, transport: httpx2.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        # Redirects are not followed, so requests only ever go to the addresses in boards.py.
        self._http = httpx2.Client(transport=transport, timeout=30, headers=HEADERS, follow_redirects=False)
        self._sleep = sleep
        self._last_site: str | None = None

    def get_json(self, url: str, version: str | None = None) -> tuple[object, str | None]:
        """The reply and its version. With the `version` you already have, the reply is NOT_CHANGED if it is the same."""
        response = self._get(url, version)
        return (NOT_CHANGED, version) if response is None else (_parse(response), response.headers.get("ETag"))

    def get_text(self, url: str) -> str:
        """The reply as text, unpacked if it is a .gz file."""
        content = self._get(url).content
        if content[:2] == b"\x1f\x8b":
            try:
                content = zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(content, MAX_BYTES + 1)
            except zlib.error as error:
                raise SourceError("its reply was damaged.") from error
        if len(content) > MAX_BYTES:
            raise SourceError("its reply was too large to use.")
        return content.decode("utf-8", "replace")

    def _get(self, url: str, version: str | None = None) -> httpx2.Response | None:
        """None if nothing changed since `version`."""
        problem = ""
        for attempt in range(ATTEMPTS):
            if attempt == 0 and site_of(url) == self._last_site:
                self._sleep(GAP_SECONDS)
            self._last_site = site_of(url)
            wait = 2.0**attempt
            try:
                response = self._http.get(url, headers={"If-None-Match": version} if version else None)
            except httpx2.TimeoutException:
                problem = "it took too long to answer"
            except httpx2.TransportError:
                problem = "it could not be reached"
            else:
                if response.status_code == 200:
                    return response
                if response.status_code == 304 and version:
                    return None
                if response.status_code == 404:
                    raise NoSuchBoard("there is no such board. It may have moved.")
                if response.status_code != 429 and response.status_code < 500:
                    kind = NoSuchBoard if response.is_redirect else SourceError  # Keka sends you elsewhere for an unknown name.
                    raise kind(f"it refused the request (HTTP {response.status_code}).")
                problem = "it is rate limiting" if response.status_code == 429 else "it is having problems"
                problem += f" (HTTP {response.status_code})"
                wait = _retry_after(response) or wait
            if wait > MAX_WAIT_SECONDS:
                raise SourceError(f"{problem} and asked for a wait of {wait:.0f} seconds. Try again later.")
            if attempt < ATTEMPTS - 1:
                self._sleep(wait)
        raise SourceError(f"{problem}. Tried {ATTEMPTS} times.")


def site_of(url: str) -> str:
    """ "acme.keka.com" and "bolt.keka.com" are one site, so they share the gap between requests."""
    return ".".join(urlsplit(url).netloc.split(".")[-2:])


def _parse(response: httpx2.Response) -> object:
    if len(response.content) > MAX_BYTES:
        raise SourceError("its reply was too large to use.")
    try:
        return response.json()
    except ValueError as error:
        raise SourceError("its reply was not valid JSON.") from error


def _retry_after(response: httpx2.Response) -> float | None:
    try:
        return max(0.0, float(response.headers.get("Retry-After", "")))
    except ValueError:
        return None
