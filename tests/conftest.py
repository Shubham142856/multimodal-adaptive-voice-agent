# tests/conftest.py
"""pytest configuration for async test support."""

import pytest


def pytest_configure(config):
    """Register asyncio mode."""
    config.addinivalue_line(
        "markers", "asyncio: mark test as async"
    )


@pytest.fixture(autouse=True)
def nothing_refunded_yet():
    """The sample shop lives in memory, so a refund made by one test would be seen by the next."""
    from src.tools.business_tools import _PAYMENTS
    for payment in _PAYMENTS.values():
        payment["refund_id"] = None
    yield
