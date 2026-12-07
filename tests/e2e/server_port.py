"""Listening sockets for the browser test servers on ports browsers accept."""

from __future__ import annotations

import socket
from collections.abc import Callable

# Ports that browsers refuse to connect to (`net::ERR_UNSAFE_PORT`): the
# "bad port" list of the Fetch Standard, https://fetch.spec.whatwg.org/#port-blocking
UNSAFE_PORTS: frozenset[int] = frozenset(
    {
        0, 1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79,
        87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137,
        139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540,
        548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049,
        3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679,
        6697, 10080,
    }
)  # fmt: skip


def _is_safe_port(port: int) -> bool:
    """Return whether browsers connect to a port.

    Parameters
    ----------
    port : int
        Port number.

    Returns
    -------
    bool
        ``True`` unless the port is in `UNSAFE_PORTS`.
    """
    return port not in UNSAFE_PORTS


def listening_socket(
    is_allowed: Callable[[int], bool] = _is_safe_port, attempts: int = 20
) -> socket.socket:
    """Bind a TCP socket on ``127.0.0.1`` to a port the OS picks and ``is_allowed`` accepts.

    A rejected socket stays open while the next one binds, so the OS does not
    pick the same port again; every rejected socket is closed before returning
    or raising.

    Parameters
    ----------
    is_allowed : Callable[[int], bool], optional
        Whether a port may be used; by default, a port not in `UNSAFE_PORTS`.
    attempts : int, optional
        How many ports to try before giving up.

    Returns
    -------
    socket.socket
        A socket bound to an allowed port, not yet listening.

    Raises
    ------
    RuntimeError
        If ``is_allowed`` rejects ``attempts`` ports in a row.
    """
    rejected: list[socket.socket] = []
    try:
        for _ in range(attempts):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
                allowed = is_allowed(port)
            except BaseException:
                sock.close()
                raise
            if allowed:
                return sock
            rejected.append(sock)
        ports = ", ".join(str(sock.getsockname()[1]) for sock in rejected)
        raise RuntimeError(f"no allowed port after {attempts} attempts; rejected: {ports}")
    finally:
        for sock in rejected:
            sock.close()
