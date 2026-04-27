"""
Art-Net → Hue Entertainment v2 bridge

uv run --frozen main.py

Logs minimally — connect/disconnect events and a once-per-hour heartbeat
"""
import asyncio
import logging
import struct
import time
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from hue_entertainment_pykit import (
    create_bridge, Entertainment, Streaming, setup_logs,
)

# ─── Hue config ────────────────────────────────────────────────────────
HUE_BRIDGE_IP         = "1.2.3.4"
HUE_BRIDGE_ID         = "ccffccffccffcc"
HUE_SWVERSION         = 2068173
HUE_USERNAME          = "cccccc-xxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
HUE_CLIENTKEY         = "123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
HUE_APP_ID            = "aaaaaaaa-9999-bbbb-8888-a9b8a9b8a9b8"
HUE_ENTERTAINMENT_RID = "cccccccc-7777-dddd-6666-c7d6c7d6c7d6"

# ─── Art-Net config ────────────────────────────────────────────────────
ARTNET_PORT     = 6454
ARTNET_UNIVERSE = 0
COLOR_SPACE     = "rgb"
MAX_SEND_HZ     = 50

# 9-channel mapping (DMX_R_byte_index 0-based → Hue channel_id)
CHANNEL_MAP = {
    0:  0, 3:  1, 6:  2, 9:  3, 12: 4,
    15: 5, 18: 6, 21: 7, 24: 8,
}

# ─── Logging — minimal ─────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("artnet_hue")

# Silence pykit and its noisy deps — only show their warnings/errors
for noisy in (
    "hue_entertainment_pykit",
    "hue_entertainment_pykit.bridge.entertainment_configuration_repository",
    "hue_entertainment_pykit.network.dtls",
    "urllib3",
    "zeroconf",
):
    logging.getLogger(noisy).setLevel(logging.WARNING)

# pykit's setup_logs() configures its own handlers — call it but at WARNING
setup_logs(level=logging.WARNING)

# ─── Art-Net parser ────────────────────────────────────────────────────
ARTNET_HEADER = b"Art-Net\x00"
OP_DMX = 0x5000

class ArtnetDmxProtocol(asyncio.DatagramProtocol):
    def __init__(self, on_frame):
        self.on_frame = on_frame
    def datagram_received(self, data, addr):
        if len(data) < 18 or data[:8] != ARTNET_HEADER:
            return
        if struct.unpack("<H", data[8:10])[0] != OP_DMX:
            return
        universe = data[14] | (data[15] << 8)
        length = struct.unpack(">H", data[16:18])[0]
        if 18 + length > len(data):
            return
        self.on_frame(universe, data[18:18 + length])

# ─── Main ──────────────────────────────────────────────────────────────
async def main():
    log.info("Starting — connecting to bridge %s", HUE_BRIDGE_IP)
    bridge = create_bridge(
        identification=HUE_BRIDGE_ID,
        rid=HUE_ENTERTAINMENT_RID,
        ip_address=HUE_BRIDGE_IP,
        swversion=HUE_SWVERSION,
        username=HUE_USERNAME,
        hue_app_id=HUE_APP_ID,
        clientkey=HUE_CLIENTKEY,
        name="ArtnetHue",
    )
    ent = Entertainment(bridge)
    cfg = ent.get_entertainment_configs()[HUE_ENTERTAINMENT_RID]
    strm = Streaming(bridge, cfg, ent.get_ent_conf_repo())
    strm.start_stream()
    strm.set_color_space(COLOR_SPACE)
    log.info("Hue streaming session ready.")

    min_interval = 1.0 / MAX_SEND_HZ if MAX_SEND_HZ else 0
    state = {
        "last_send":  0.0,
        "frames":     0,
        "total":      0,
        "tx_active":  False,
        "last_pkt":   0.0,
    }

    def on_dmx(universe, dmx):
        if universe != ARTNET_UNIVERSE:
            return
        now = time.monotonic()
        if min_interval and (now - state["last_send"]) < min_interval:
            return
        state["last_send"] = now
        state["frames"] += 1
        state["total"]  += 1
        state["last_pkt"] = now
        if not state["tx_active"]:
            state["tx_active"] = True
            log.info("TouchDesigner connected — receiving Art-Net")
        for r_byte, ch_id in CHANNEL_MAP.items():
            if r_byte + 2 >= len(dmx):
                continue
            r = dmx[r_byte]     / 255.0
            g = dmx[r_byte + 1] / 255.0
            b = dmx[r_byte + 2] / 255.0
            try:
                strm.set_input((r, g, b, ch_id))
            except Exception as e:
                log.error("set_input ch %d failed: %s", ch_id, e)

    loop = asyncio.get_event_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: ArtnetDmxProtocol(on_dmx),
        local_addr=("0.0.0.0", ARTNET_PORT),
        allow_broadcast=True, reuse_port=True,
    )
    log.info("Art-Net listening on UDP 0.0.0.0:%d (universe %d) — waiting for TD",
             ARTNET_PORT, ARTNET_UNIVERSE)

    try:
        while True:
            # Watchdog: detect TD disconnect after 5s of silence.
            # Heartbeat: every hour, emit summary.
            for _ in range(360):       # 360 × 10s = 1h
                await asyncio.sleep(10)
                if state["tx_active"] and (time.monotonic() - state["last_pkt"]) > 5:
                    log.info("TouchDesigner disconnected — no packets for 5s "
                             "(received %d frames this session)", state["total"])
                    state["tx_active"] = False
                    state["total"] = 0
            log.info("hourly heartbeat — frames last hour: %d, currently %s",
                     state["frames"],
                     "active" if state["tx_active"] else "idle")
            state["frames"] = 0
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        log.info("Shutting down")
        transport.close()
        try:
            strm.stop_stream()
        except Exception:
            pass

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Stopped by user")
