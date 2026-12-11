"""Work out what changed between two polls (power, disc, content) for device triggers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .const import (
    EVENT_CONTENT_STARTED,
    EVENT_CONTENT_STOPPED,
    EVENT_DISC_INSERTED,
    EVENT_DISC_REMOVED,
    EVENT_POWER_OFF,
    EVENT_POWER_ON,
)

if TYPE_CHECKING:
    from .coordinator import SonyBdpData


def transitions(old: SonyBdpData, new: SonyBdpData) -> list[tuple[str, dict[str, str]]]:
    """Events between two polls. Nothing is reported when either poll could not reach the player."""
    if not (old.reachable and new.reachable):
        return []
    if old.ready != new.ready:
        return [(EVENT_POWER_ON if new.ready else EVENT_POWER_OFF, {})]
    if not new.ready:
        return []

    found: list[tuple[str, dict[str, str]]] = []
    if old.disc is not None and (new.disc is None or old.disc_format != new.disc_format):
        found.append((EVENT_DISC_REMOVED, {"disc_format": old.disc_format or ""}))
    if new.disc is not None and (old.disc is None or old.disc_format != new.disc_format):
        found.append((EVENT_DISC_INSERTED, {"disc_format": new.disc_format or ""}))
    if old.content_active != new.content_active:
        found.append(
            (EVENT_CONTENT_STARTED if new.content_active else EVENT_CONTENT_STOPPED, {})
        )
    return found
