# Automations

The player has an **Events** entity. In the automation editor, choose *Add trigger*, pick your player, then
*Event received*, and tick the events you want. It reports the events in the table below (limited mode has no disc events).

In newer Home Assistant versions the device triggers described here are not listed when you pick the device; they
are under *By type > Generic: Device*. Existing automations that use them keep working.

The player offers **device triggers**. They add no entities. In the automation editor, choose *Device* as the trigger type, pick your
player, and choose one of the events below from the list. Events are noticed when the integration polls the player, so they can arrive a
few seconds after the change (see [polling](polling.md)). Nothing fires for the state the player was already in when Home Assistant
started, and nothing fires while the player cannot be reached.

| Trigger (`type`) | When |
| --- | --- |
| `power_on` | The player went from off to on. |
| `power_off` | The player went from on to off. |
| `disc_inserted` | A disc went in. The event data has a `disc_format` field, such as `UHD BD-ROM`. |
| `disc_removed` | A disc came out. It also has `disc_format`. Swapping discs gives `disc_removed` then `disc_inserted`. |
| `content_started` | A disc, the built-in video player or an app came up: menu, playing or paused, the player cannot say which. Apps are found by a periodic check, so they can be noticed up to a minute late (see [troubleshooting](troubleshooting.md)). |
| `content_stopped` | Back at the Home screen. |

Power events do not also report a disc coming or going. Turning the player on with a disc inside does not fire `disc_inserted`.

## Examples

In YAML, `device_id` is the id of your player (the editor fills it in). Replace it with yours.

```yaml
automation:
  - alias: Player content started
    triggers:
      - trigger: device
        domain: sony_ubp
        device_id: 0123456789abcdef0123456789abcdef
        type: content_started
    actions:
      - action: scene.turn_on
        target:
          entity_id: scene.movie_time
```

To use the disc format, trigger on the bus event instead. The event is `sony_ubp_event` and carries `device_id`, `type` and, for disc
events, `disc_format`:

```yaml
automation:
  - alias: Disc inserted
    triggers:
      - trigger: event
        event_type: sony_ubp_event
        event_data:
          device_id: 0123456789abcdef0123456789abcdef
          type: disc_inserted
    actions:
      - action: notify.notify
        data:
          message: "Disc inserted: {{ trigger.event.data.disc_format }}"
```
