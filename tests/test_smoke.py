"""Minimal smoke test for appport-sdk."""

from appport_sdk import __version__


def test_version() -> None:
    assert __version__ == "0.0.1"
