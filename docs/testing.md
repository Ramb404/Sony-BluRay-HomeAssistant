# Testing and development

[Documentation index](README.md) · [Project README](../README.md)

## Test tool

`tools/sonytool` is the small command-line program used to verify the protocol on real hardware (pairing,
status probes, a gentle `lite` poller, button sending, DIAL apps, Wake-on-LAN). If you are interested in testing your player, especially if it is of a similar, but different model, build a Windows exe with
`GOOS=windows GOARCH=amd64 go build -o sonytool.exe .` from that folder.

## Development

```
python -m venv venv && venv/bin/pip install pytest-homeassistant-custom-component
venv/bin/python -m pytest
```

The tests run the real client and coordinator against a simulated player (`tests/mock_player.py`), so they run anywhere
without hardware. The integration itself has been tested on a real UBP-X700 (including every remote button) and a BDP-S3700, where everything tried worked the same.
