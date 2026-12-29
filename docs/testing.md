# Testing and development

[Documentation index](README.md) · [Project README](../README.md)

## Test tool

`tools/sonytool` is a small program for testing a Blu-ray player on your own network. It is how this integration was
verified on players, and it is the easiest way to help add support for another model. See
[tools/sonytool/README.md](../tools/sonytool/README.md) for the step-by-step instructions. In short: run
`sonytool.exe`, answer a few questions, and send back the report file it saves to your Downloads folder.

## Development

```
python -m venv venv && venv/bin/pip install -r requirements_test.txt
venv/bin/python -m pytest
```

That tests against the newest Home Assistant and needs Python 3.14. To test against the oldest supported version instead,
use Python 3.13 and `requirements_test_minimum.txt`.

The tests run the real client and coordinator against a simulated player (`tests/mock_player.py`), so they run anywhere
without hardware. The integration itself has been tested on a UBP-X700 (including every remote button) and a BDP-S3700, where everything tried worked the same.
