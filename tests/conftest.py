"""Shared test setup."""

import pytest

from custom_components.sony_ubp import config_flow


@pytest.fixture(autouse=True)
def _no_probe_delay(monkeypatch):
    """Setup retries a failed probe; do not wait between attempts in tests."""
    monkeypatch.setattr(config_flow, "PROBE_RETRY_DELAY", 0)
