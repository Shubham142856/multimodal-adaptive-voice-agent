# tests/conftest.py
"""pytest configuration for async test support."""

import pytest


def pytest_configure(config):
    """Register asyncio mode."""
    config.addinivalue_line(
        "markers", "asyncio: mark test as async"
    )
