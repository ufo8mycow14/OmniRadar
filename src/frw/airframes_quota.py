from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable
from email.message import Message
from http.client import HTTPResponse
from typing import Any, cast
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from .api_data_providers import Headers, _NoRedirectHandler, _retry_after


_WINDOWS = {'minute': (60, 10), 'hour': (3600, 100), 'day': (86400, 500)}


def _limits(headers: Headers, name: str, field: str) -> dict[str, int]:
    value = headers.get(name, '')
    if not isinstance(value, str) or len(value) > 1024:
        return {}
    return {window.lower(): int(count) for window, count in re.findall(
        rf'(?:^|,)\s*(minute|hour|day)\s*;\s*{re.escape(field)}\s*=\s*"?([0-9]{{1,9}})"?(?=\s*(?:;|,|$))',
        value,
        flags=re.IGNORECASE,
    )}


class AirframesQuota:
    """Share the account's UTC request windows across lookups and catalogue queries."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._generation = 0
        self._opener = build_opener(_NoRedirectHandler())
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._generation += 1
            self._retry_at = 0.0
            self._caps = {name: cap for name, (_, cap) in _WINDOWS.items()}
            self._remaining = dict(self._caps)
            self._expiry = dict.fromkeys(_WINDOWS, 0)
            self._reported = False

    def _refresh(self, now: float) -> int:
        retry_at = self._retry_at
        for name, (seconds, _) in _WINDOWS.items():
            if now >= self._expiry[name]:
                self._expiry[name] = (int(now) // seconds + 1) * seconds
                self._remaining[name] = self._caps[name]
            if not self._remaining[name]:
                retry_at = max(retry_at, self._expiry[name])
        return max(0, math.ceil(retry_at - now))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            retry = self._refresh(self._clock())
            text = 'API remaining: ' if self._reported else 'Free API allowance: '
            text += ' · '.join(f'{self._remaining[name]}/{cap} per {name}' for name, cap in self._caps.items())
            if retry:
                text += f' · Paused for {retry} s'
            return {'limits': self._caps.copy(), 'remaining': self._remaining.copy(),
                    'retry_after': retry, 'reported': self._reported, 'message': text}

    def open(self, request: Request, timeout: float) -> HTTPResponse:
        if not request.has_header('Authorization'):
            return cast(HTTPResponse, self._opener.open(request, timeout=timeout))
        with self._lock:
            now = self._clock()
            retry = self._refresh(now)
            if retry:
                headers = Message()
                headers['Retry-After'] = str(retry)
                raise HTTPError(request.full_url, 429, 'Airframes quota reached', headers, None)
            generation = self._generation
            for window in _WINDOWS:
                self._remaining[window] -= 1
        try:
            response = self._opener.open(request, timeout=timeout)
        except HTTPError as error:
            self._observe(error.headers, generation, now, error.code == 429)
            raise
        self._observe(response.headers, generation, now, False)
        return cast(HTTPResponse, response)

    def _observe(self, headers: Headers | None, generation: int, started: float, limited: bool) -> None:
        headers = headers or {}
        caps = _limits(headers, 'RateLimit-Policy', 'q')
        remaining = _limits(headers, 'RateLimit', 'a')
        with self._lock:
            if generation != self._generation:
                return
            now = self._clock()
            if limited:
                retry = _retry_after(headers.get('Retry-After')) or 60
                self._retry_at = max(self._retry_at, now + min(86400, retry))
            for name, count in remaining.items():
                cap = caps.get(name, self._caps[name])
                if not cap or count > cap or now >= self._expiry[name] or started < self._expiry[name] - _WINDOWS[name][0]:
                    continue
                spent = self._caps[name] - self._remaining[name]
                self._caps[name] = cap
                self._remaining[name] = max(0, min(count, cap - spent))
                self._reported = True
