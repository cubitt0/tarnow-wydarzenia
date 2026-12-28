"""No test reaches the network: a real service answered some of them slowly, and the suite went from 2 minutes to 12
(27.12.2026). Looking a host up or connecting anywhere but this machine fails at once, as it does offline."""
import ipaddress
import socket

import pytest

_getaddrinfo, _connect = socket.getaddrinfo, socket.socket.connect


def _here(host) -> bool:
    host = host.decode() if isinstance(host, bytes) else host
    if host in (None, "", "localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _lookup(host, *args, **kw):
    if not _here(host):
        raise socket.gaierror(socket.EAI_NONAME, f"no network in tests: {host}")
    return _getaddrinfo(host, *args, **kw)


def _connecting(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _here(address[0]):
        raise OSError(f"no network in tests: {address[0]}")
    return _connect(self, address)


@pytest.fixture(autouse=True, scope="session")
def no_network():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "getaddrinfo", _lookup)
        mp.setattr(socket.socket, "connect", _connecting)
        yield
