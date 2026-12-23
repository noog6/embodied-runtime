"""Environment prerequisite for tests that need a real Unix socket."""

import errno
import socket
import unittest


def require_unix_socket() -> None:
    """Probe creation only. Let all filesystem, bind and application errors surface."""
    try:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except PermissionError as exc:
        if exc.errno != errno.EPERM:
            raise
        raise unittest.SkipTest("Host policy denies AF_UNIX socket creation (EPERM)") from exc
    probe.close()
