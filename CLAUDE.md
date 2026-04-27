# CLAUDE.md

Guidance for Claude Code in this repo.

## Commands

- Run: `uv run --frozen main.py`
- Add dep: `uv add <pkg>` (commit `pyproject.toml` + `uv.lock`)
- Python 3.12 required (`.python-version`).

No tests, no linter.

## Architecture

Single-file async bridge (`main.py`) — receive Art-Net DMX over UDP from TouchDesigner, forward as Hue Entertainment v2 DTLS stream to Philips Hue bridge.

Data flow:
1. `ArtnetDmxProtocol` (asyncio DatagramProtocol) listen UDP `ARTNET_PORT` (6454), parse Art-Net header + OpDmx packets, filter by `ARTNET_UNIVERSE`.
2. `on_dmx` callback rate-limit to `MAX_SEND_HZ` (50 Hz), read RGB triplets from DMX bytes per `CHANNEL_MAP` (DMX byte index → Hue channel_id, 9 channels stride 3), normalize 0..1 floats, call `strm.set_input((r,g,b,ch_id))`.
3. `hue_entertainment_pykit` `Streaming` session (via `create_bridge` + `Entertainment`) handle DTLS handshake + frame TX to bridge.
4. Main loop = watchdog + heartbeat: 5s silence → log disconnect + reset session counter; hourly → log frame count.

Constants top of `main.py`:
- `HUE_*` — bridge identity + auth (per-deployment secrets, currently placeholders).
- `CHANNEL_MAP` — DMX-to-Hue channel layout. Edit if fixture count/layout changes.
- `MAX_SEND_HZ` — Hue Entertainment caps near 50 Hz; raising risks bridge dropping frames.

## Logging

Minimal by design — connect/disconnect + hourly heartbeat at INFO. `hue_entertainment_pykit`, `urllib3`, `zeroconf` clamped to WARNING. Logs to stderr; `logs/philipsLightsLogs.log` operator-managed (not written by code).
