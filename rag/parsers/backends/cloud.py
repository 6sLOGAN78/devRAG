"""Bounded, cancellable response reads for operator-configured cloud parsers."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from threading import Event
from typing import Any

import httpx

from rag.parsers.backend_registry import BackendUnavailable

RESULT_LIMIT = 32 * 1024 * 1024


class CloudFailure(BackendUnavailable):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.code, self.status = code, status


def json_object(raw: bytes) -> dict[str, Any]:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate key")
        return result

    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise BackendUnavailable() from None
    if not isinstance(value, dict):
        raise BackendUnavailable()
    return value


class CloudRequest:
    def __init__(self, budget: float, stopped: Event | None):
        self.deadline = time.monotonic() + budget
        self.stopped = stopped or Event()

    def remaining(self) -> float:
        if self.stopped.is_set():
            raise CloudFailure("backend_cancelled", 503)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise CloudFailure("backend_timeout", 504)
        return remaining

    def wait(self) -> None:
        self.stopped.wait(min(2, self.remaining()))
        self.remaining()

    def stream(self, client: httpx.Client, method: str, url: str, *, limit: int, expected: str | None = None,
               **kwargs: Any) -> Iterator[bytes]:
        try:
            with client.stream(method, url, timeout=min(10, self.remaining()), **kwargs) as response:
                status = response.status_code
                if status in {401, 403}:
                    raise CloudFailure("backend_forbidden", 502)
                if status in {408, 504}:
                    raise CloudFailure("backend_timeout", 504)
                if status != 200 or (expected and response.headers.get("content-type", "").split(";", 1)[0] != expected):
                    raise BackendUnavailable()
                received = 0
                for part in response.iter_bytes():
                    self.remaining()
                    received += len(part)
                    if received > limit:
                        raise BackendUnavailable()
                    yield part
                self.remaining()
        except httpx.TimeoutException:
            raise CloudFailure("backend_timeout", 504) from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            raise BackendUnavailable() from None
