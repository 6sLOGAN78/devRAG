"""Operator PDF services stop at one total deadline and on Stop, even inside the response headers (audit R2 WR-07)."""
from __future__ import annotations

import inspect
import socket
import threading
import time

import pytest

from rag.parsers import backend_registry
from rag.parsers.backends import docling, mineru, opendataloader

pytestmark = pytest.mark.unit
PDF = b"%PDF-1.4\n"


class SlowHeaders:
    """A real server that accepts the request, then sends one header byte at a time and never finishes."""

    def __init__(self) -> None:
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.accepted, self.closed = threading.Event(), threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        connection, _ = self.server.accept()
        self.accepted.set()
        try:
            connection.sendall(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            while True:
                connection.sendall(b"a")
                self.closed.wait(0.05)
        except OSError:
            self.closed.set()
        finally:
            connection.close()


@pytest.fixture
def slow():
    server = SlowHeaders()
    yield server
    server.server.close()


CALLS = [("request_json", {}), ("request_attachment", {"request_id": "r" * 32})]


@pytest.mark.parametrize(("name", "fields"), CALLS)
def test_slow_headers_end_at_the_total_deadline(slow, name, fields):
    endpoint = backend_registry.BackendEndpoint(f"http://127.0.0.1:{slow.port}", "1.0")
    started = time.monotonic()
    with pytest.raises(backend_registry.BackendUnavailable):
        getattr(backend_registry, name)(endpoint, "/convert", PDF, fields, budget=0.6)
    assert time.monotonic() - started < 3
    assert slow.closed.wait(3), "the connection must be closed, not abandoned"


@pytest.mark.parametrize(("name", "fields"), CALLS)
def test_stop_interrupts_a_waiting_call(slow, name, fields):
    endpoint = backend_registry.BackendEndpoint(f"http://127.0.0.1:{slow.port}", "1.0")
    stopped = threading.Event()
    threading.Thread(target=lambda: (slow.accepted.wait(5), stopped.set()), daemon=True).start()
    started = time.monotonic()
    with pytest.raises(backend_registry.BackendUnavailable):
        getattr(backend_registry, name)(endpoint, "/convert", PDF, fields, stopped=stopped)
    assert time.monotonic() - started < 3


def test_no_watcher_thread_outlives_its_call(slow):
    endpoint = backend_registry.BackendEndpoint(f"http://127.0.0.1:{slow.port}", "1.0")
    with pytest.raises(backend_registry.BackendUnavailable):
        backend_registry.request_json(endpoint, "/convert", PDF, {}, budget=0.3)
    assert not [thread for thread in threading.enumerate() if thread.name == "pdf-backend-deadline"]


@pytest.mark.parametrize("module", [docling, mineru, opendataloader])
def test_every_operator_driver_accepts_the_stop_signal_and_budget(module):
    assert {"stopped", "budget"} <= set(inspect.signature(module.parse).parameters)
