"""Polite async HTTP client for Divar's public web API.

* global rate limit (requests/second) + concurrency cap
* retries with exponential backoff + jitter on 429 / 5xx / network errors
* honours ``Retry-After``
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any

import httpx

from app.settings import Settings

log = logging.getLogger(__name__)

SEARCH_PATH = "/v8/postlist/w/search"
DETAIL_PATH = "/v8/posts-v2/web/{token}"


class DivarError(RuntimeError):
    pass


class PostGone(DivarError):
    """The ad was deleted / expired (404/410)."""


class RateLimiter:
    """Global, adaptive (AIMD) rate limiter.

    * ``penalize()`` on HTTP 429: pause *all* requests for a cool-down and cut the rate by 40 %
    * ``reward()`` on success: after a streak of successes, raise the rate by 10 % (up to the max)
    """

    MIN_RATE = 0.3
    REWARD_STREAK = 40

    def __init__(self, rate_per_sec: float):
        self.max_rate = rate_per_sec
        self.rate = rate_per_sec
        self._lock = asyncio.Lock()
        self._next = 0.0
        self._blocked_until = 0.0
        self._streak = 0
        self._cooldown = 10.0

    async def wait(self) -> None:
        if self.rate <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            target = max(self._next, self._blocked_until)
            if target > now:
                await asyncio.sleep(target - now)
                now = time.monotonic()
            self._next = now + 1.0 / self.rate

    def penalize(self, retry_after: float | None = None) -> float:
        self._streak = 0
        self.rate = max(self.MIN_RATE, self.rate * 0.6)
        pause = retry_after if retry_after else self._cooldown
        self._cooldown = min(120.0, self._cooldown * 1.5)
        self._blocked_until = max(self._blocked_until, time.monotonic() + pause)
        return pause

    def pause(self, seconds: float) -> None:
        """Block all requests (e.g. during a network outage) without lowering the rate."""
        self._blocked_until = max(self._blocked_until, time.monotonic() + seconds)

    def reward(self) -> None:
        self._streak += 1
        if self._streak >= self.REWARD_STREAK:
            self._streak = 0
            self._cooldown = max(10.0, self._cooldown / 1.5)
            self.rate = min(self.max_rate, self.rate * 1.1)


class DivarClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._limiter = RateLimiter(settings.requests_per_second)
        self._sem = asyncio.Semaphore(max(1, settings.concurrency))
        self.request_count = 0
        self.throttled = 0
        self._client = httpx.AsyncClient(
            base_url=settings.divar_api_base,
            timeout=settings.request_timeout,
            proxy=settings.http_proxy or None,
            transport=transport,
            headers={
                "User-Agent": settings.user_agent,
                "Accept": "application/json",
                "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.5",
                "Origin": settings.divar_web_base,
                "Referer": settings.divar_web_base + "/",
            },
            follow_redirects=True,
        )

    async def __aenter__(self) -> DivarClient:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, url: str, json: dict | None = None) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(self.settings.max_retries + 1):
            async with self._sem:
                await self._limiter.wait()
                self.request_count += 1
                try:
                    resp = await self._client.request(method, url, json=json)
                except httpx.HTTPError as exc:  # network / DNS / timeout
                    last_exc = exc
                    delay = self._backoff(attempt)
                    if isinstance(exc, httpx.ConnectError):
                        self._limiter.pause(delay)  # connectivity is shared: hold every request
                    log.warning("divar %s %s failed (%s), retry in %.1fs", method, url, exc, delay)
                else:
                    if resp.status_code in (404, 410):
                        raise PostGone(url)
                    if resp.status_code == 200:
                        self._limiter.reward()
                        return resp.json()
                    if resp.status_code == 429:
                        retry_after = resp.headers.get("Retry-After")
                        pause = self._limiter.penalize(
                            float(retry_after) if retry_after and retry_after.isdigit() else None
                        )
                        self.throttled += 1
                        last_exc = DivarError("HTTP 429")
                        delay = 0.0  # the limiter itself now blocks every request for `pause` seconds
                        log.warning(
                            "divar rate limit (429): pausing %.0fs, rate now %.2f req/s",
                            pause,
                            self._limiter.rate,
                        )
                    elif resp.status_code >= 500:
                        delay = self._backoff(attempt)
                        last_exc = DivarError(f"HTTP {resp.status_code}")
                        log.warning("divar %s %s -> %s, retry in %.1fs", method, url, resp.status_code, delay)
                    else:
                        raise DivarError(f"HTTP {resp.status_code} for {url}: {resp.text[:200]}")
            if attempt < self.settings.max_retries:
                await asyncio.sleep(delay)
        raise DivarError(f"giving up on {url}: {last_exc}")

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(60.0, 2.0 * (2**attempt)) + random.uniform(0, 1.5)

    async def search(
        self,
        city_id: str,
        brand_model: str | None = None,
        pagination_data: dict | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """One result page of the phone category, by Divar model slug and/or free text."""
        data: dict[str, Any] = {"category": {"str": {"value": "mobile-phones"}}}
        if brand_model:
            data["brand_model"] = {"repeated_string": {"value": [brand_model]}}
        search_data: dict[str, Any] = {"form_data": {"data": data}}
        if query:
            search_data["query"] = query
        body: dict[str, Any] = {"city_ids": [city_id], "search_data": search_data}
        if pagination_data:
            body["pagination_data"] = pagination_data
        return await self._request("POST", SEARCH_PATH, json=body)

    async def post_detail(self, token: str) -> dict[str, Any]:
        return await self._request("GET", DETAIL_PATH.format(token=token))
