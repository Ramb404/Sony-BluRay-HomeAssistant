# Automations

The **Events** entity (`event.<player name>_events`) fires when something changes on the player. Use it as a trigger instead of
watching several sensors yourself. Events are noticed when the integration polls the player, so they can arrive a few seconds after
the change (see [polling](polling.md)). Nothing fires for the state the player was already in when Home Assistant started, and nothing
fires while the player cannot be reached.

| Event type | When |
| --- | --- |
| `power_on` | The player went from off to on. |
| `power_off` | The player went from on to off. |
| `disc_inserted` | A disc went in. The event has a `disc_format` attribute, such as `UHD BD-ROM`. |
| `disc_removed` | A disc came out. It also has `disc_format`. Swapping discs gives `disc_removed` then `disc_inserted`. |
| `content_started` | A disc or app came up (menu, playing or paused: the player cannot say which). |
| `content_stopped` | Back at the Home screen. |

Power events do not also report a disc coming or going. Turning the player on with a disc inside does not fire `disc_inserted`.

## Examples

Run a scene when something starts. Replace the entity names with yours.

```yaml
automation:
  - alias: Player content started
    triggers:
      - trigger: state
        entity_id: event.family_room_uhd_blu_ray_events
        attribute: event_type
        to: content_started
    actions:
      - action: scene.turn_on
        target:
          entity_id: scene.movie_time
```

Send a notification saying which disc went in:

```yaml
automation:
  - alias: Disc inserted
    triggers:
      - trigger: state
        entity_id: event.family_room_uhd_blu_ray_events
        attribute: event_type
        to: disc_inserted
    actions:
      - action: notify.notify
        data:
          message: "Disc inserted: {{ trigger.to_state.attributes.disc_format }}"
```

In the automation editor you can also pick the entity as a trigger and choose the event types from a list.
