"""Tests of the listening sockets of the browser test servers."""

from __future__ import annotations

import socket

import pytest
from server_port import UNSAFE_PORTS, listening_socket

# The autouse fixtures of tests/e2e/conftest.py use a browser page.
pytestmark = pytest.mark.e2e


def test_listening_socket_skips_a_rejected_port() -> None:
    """A rejected port is skipped and the returned port is allowed."""
    seen: list[int] = []

    def is_allowed(port: int) -> bool:
        """Reject only the first port seen."""
        seen.append(port)
        return port != seen[0]

    sock = listening_socket(is_allowed)
    try:
        port = sock.getsockname()[1]
        assert port != seen[0]
        assert is_allowed(port)
    finally:
        sock.close()


def test_listening_socket_raises_when_every_port_is_rejected() -> None:
    """Rejecting every port raises after the given number of attempts."""
    seen: list[int] = []

    def is_allowed(port: int) -> bool:
        """Reject every port."""
        seen.append(port)
        return False

    with pytest.raises(RuntimeError) as excinfo:
        listening_socket(is_allowed, attempts=3)
    assert len(seen) == 3
    for port in seen:
        assert str(port) in str(excinfo.value)
        # The rejected socket was closed, so its port can be bound again.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", port))


def test_listening_socket_avoids_unsafe_ports_by_default() -> None:
    """The default check returns a port browsers connect to."""
    sock = listening_socket()
    try:
        assert sock.getsockname()[1] not in UNSAFE_PORTS
    finally:
        sock.close()


def test_unsafe_ports_follow_the_fetch_standard() -> None:
    """The list holds the Fetch Standard's bad ports and not a common port."""
    assert {6000, 6665, 10080} <= UNSAFE_PORTS
    assert 8080 not in UNSAFE_PORTS
