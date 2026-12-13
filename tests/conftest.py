"""Shared test setup."""

import pytest

from custom_components.sony_ubp import config_flow


@pytest.fixture(autouse=True)
def _no_probe_delay(monkeypatch):
    """Setup retries a failed probe; do not wait between attempts in tests."""
    monkeypatch.setattr(config_flow, "PROBE_RETRY_DELAY", 0)


@pytest.fixture(autouse=True)
def _no_app_scan_gap(monkeypatch):
    """The app scan pauses between requests to be gentle on the player; not in tests."""
    from custom_components.sony_ubp import coordinator

    monkeypatch.setattr(coordinator, "APP_SCAN_GAP", 0)
