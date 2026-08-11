"""Shared integration-test fixtures."""
from __future__ import annotations

import socket

import pytest

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


@pytest.fixture
def block_non_local_network(monkeypatch):
    """Fails any TCP connect attempt whose target isn't the local machine.

    This is what actually proves a code path is offline-safe: mocking an
    HTTP client only proves the code *would* work if it called what we told
    it to call. Patching socket.socket.connect at the lowest level any HTTP
    library eventually goes through means even a genuine attempt to reach
    api.groq.com or huggingface.co -- from openai's SDK, requests, urllib,
    anything -- is caught here and turned into a clear failure instead of a
    real (or in a test, timed-out) network call.
    """
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in _LOCAL_HOSTS:
            raise OSError(f"blocked non-local connection attempt to {host!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
