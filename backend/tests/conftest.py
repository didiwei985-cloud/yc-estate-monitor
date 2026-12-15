"""Prevent accidental outbound connections from all automated backend tests."""
import socket
import pytest


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("ESTATE_SCHEDULER", "0")
    monkeypatch.delenv("ESTATE_ALLOW_LIVE", raising=False)
    def deny(*args, **kwargs):
        pytest.fail("Network access is forbidden in unit tests")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
