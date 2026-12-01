"""Minimal smoke test for anybridge-sdk."""

from anybridge_sdk import __version__


def test_version() -> None:
    assert __version__ == "0.0.1"