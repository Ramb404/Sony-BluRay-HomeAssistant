"""Home Assistant's test helpers, from whichever test package is installed.

The oldest supported Home Assistant only has the older community package (see requirements_test_minimum.txt).
"""

try:
    from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed, async_mock_service
except ModuleNotFoundError:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_mock_service,
    )

__all__ = ["MockConfigEntry", "async_fire_time_changed", "async_mock_service"]
