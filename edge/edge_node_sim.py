#!/usr/bin/env python3
"""
edge/edge_node_sim.py — Standalone edge node simulator.
Behaves like an ESP32 / Raspberry Pi sending sensor data to the backend.

Usage:
    python edge/edge_node_sim.py --machine my_new_lathe_01 --hz 5

This is a SEPARATE PROCESS from the backend.  It POSTs to /api/ingest over HTTP.
Demonstrates the auto-registration flow: a new machine_id + a valid device key
causes the backend to register the machine and begin baseline learning — no code
change required.

Flags:
  --host      Backend host      (default: http://localhost:8000)
  --key       X-Device-Key      (default: devkey-sim-001)
  --machine   machine_id        (default: edge_lathe_01)
  --type      machine_type      (default: cnc_mill)
  --hz        Transmit rate     (default: 5)
  --jitter    Max ts jitter (s) (default: 0.05)
  --fault     Inject fault mode (nominal|bearing_fault|thermal_fault|tool_wear)
  --duration  Stop after N seconds (0=run forever)
  --mqtt      Publish to an MQTT broker instead of HTTP, e.g. mqtt://localhost:1883
"""
from __future__ import annotations
import argparse
import json
import math
import random
import sys
import time
import urllib.error
import urllib.request

PROFILE = {
    "spindle_vib_rms":   {"base": 0.28, "noise": 0.025},
    "spindle_vib_crest": {"base": 2.70, "noise": 0.12},
    "rpm":               {"base": 2800, "noise": 30.0},
    "motor_current":     {"base": 10.2, "noise": 0.4},
    "motor_temp":        {"base": 58.0, "noise": 0.6},
    "motor_vib_rms":     {"base": 0.22, "noise": 0.02},
    "coolant_temp":      {"base": 22.0, "noise": 0.3},
    "coolant_flow":      {"base": 11.0, "noise": 0.4},
    "power_draw":        {"base": 6.8,  "noise": 0.3},
}


class EdgeNode:
    def __init__(self, machine_id: str, fault_mode: str = "nominal"):
        self.machine_id = machine_id
        self.fault_mode = fault_mode
        self._fault_progress = 0.0
        self._phases = {ch: random.uniform(0, 2 * math.pi) for ch in PROFILE}

    def _channel(self, ch: str, t: float) -> float:
        cfg = PROFILE[ch]
        base = cfg["base"]
        noise = cfg["noise"]
        phase = self._phases[ch]
        v = base + math.sin(2 * math.pi * t / 60 + phase) * noise * 0.5 + random.gauss(0, noise * 0.3)
        p = self._fault_progress
        if self.fault_mode == "bearing_fault" and ch == "spindle_vib_rms":
            v += p * base * 2.0
        elif self.fault_mode == "thermal_fault" and ch == "motor_temp":
            v += p * 70.0
        elif self.fault_mode == "tool_wear" and ch == "motor_current":
            v += p * 4.0
        return max(0.0, v)

    def sample(self, t: float) -> dict[str, float]:
        if self.fault_mode != "nominal":
            self._fault_progress = min(1.0, self._fault_progress + 0.001)
        return {ch: self._channel(ch, t) for ch in PROFILE}


def _post(url: str, key: str, payload: dict, timeout: float = 2.0) -> dict | None:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "X-Device-Key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        print(f"[ERR] HTTP {e.code}: {body[:200]}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"[ERR] {e}", file=sys.stderr)
        return None


def _mqtt_connect(url: str):
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        sys.exit("--mqtt needs paho-mqtt: pip install paho-mqtt")
    import urllib.parse

    u = urllib.parse.urlsplit(url)
    tls = u.scheme in ("mqtts", "ssl")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"forge-edge-{random.randint(0, 1 << 30)}")
    if u.username:
        client.username_pw_set(urllib.parse.unquote(u.username), urllib.parse.unquote(u.password or ""))
    if tls:
        client.tls_set()
    client.connect(u.hostname or "localhost", u.port or (8883 if tls else 1883), keepalive=30)
    client.loop_start()
    return client


def main() -> None:
    ap = argparse.ArgumentParser(description="F.O.R.G.E. Edge Node Simulator")
    ap.add_argument("--host",     default="http://localhost:8000")
    ap.add_argument("--key",      default="devkey-sim-001")
    ap.add_argument("--machine",  default="edge_lathe_01")
    ap.add_argument("--type",     default="cnc_mill", dest="machine_type",
                    help="machine_type used when this machine auto-registers (a config/machines/<type>.json)")
    ap.add_argument("--hz",       type=float, default=5.0)
    ap.add_argument("--jitter",   type=float, default=0.05, help="Max random ±ts jitter (seconds)")
    ap.add_argument("--fault",    default="nominal", choices=["nominal","bearing_fault","thermal_fault","tool_wear"])
    ap.add_argument("--duration", type=float, default=0.0, help="Stop after N seconds (0=forever)")
    ap.add_argument("--mqtt", default="", metavar="URL",
                    help="publish to an MQTT broker (mqtt://[user:pass@]host:1883) instead of HTTP; needs paho-mqtt")
    ap.add_argument("--topic", default="forge/{machine}/telemetry", help="MQTT topic ({machine} is replaced)")
    args = ap.parse_args()

    mqtt_client = _mqtt_connect(args.mqtt) if args.mqtt else None
    topic = args.topic.replace("{machine}", args.machine)

    url = f"{args.host}/api/ingest"
    node = EdgeNode(machine_id=args.machine, fault_mode=args.fault)
    interval = 1.0 / args.hz
    start_wall = time.time()
    next_tick = time.monotonic()
    sent = 0
    errors = 0

    target = f"mqtt {args.mqtt} topic={topic}" if mqtt_client else f"host={args.host}"
    print(f"[EDGE] machine={args.machine}  {target}  hz={args.hz}  "
          f"jitter=±{args.jitter}s  fault={args.fault}")
    print("[EDGE] Press Ctrl+C to stop.\n")

    try:
        while True:
            now = time.monotonic()
            if now >= next_tick:
                # Jitter: add small random offset to simulate network/clock imprecision
                jitter = random.uniform(-args.jitter, args.jitter)
                ts = time.time() + jitter
                channels = node.sample(ts)
                payload = {
                    "machine_id": args.machine,
                    "device_id":  "edge_node_sim",
                    "ts":         ts,
                    "channels":   channels,
                    "machine_type": args.machine_type,
                }
                if mqtt_client is not None:
                    info = mqtt_client.publish(topic, json.dumps(payload), qos=1)
                    if info.rc == 0:
                        sent += 1
                        if sent % int(args.hz * 5) == 0:
                            print(f"[{args.machine}] #{sent:5d} published ts={ts:.3f}")
                    else:
                        errors += 1
                        print(f"[{args.machine}] publish failed rc={info.rc}")
                    next_tick += interval
                    if args.duration > 0 and time.time() - start_wall >= args.duration:
                        break
                    continue
                resp = _post(url, args.key, payload)
                if resp:
                    sent += 1
                    state = resp.get("baseline_state", "?")
                    pct   = resp.get("baseline_pct", 0)
                    sf    = "⚠ SENSOR FAULT" if resp.get("sensor_fault") else ""
                    ooo   = " (OOO)" if resp.get("out_of_order") else ""
                    if sent % int(args.hz * 5) == 0 or sf or state != "collecting":
                        print(f"[{args.machine}] #{sent:5d}  ts={ts:.3f}  "
                              f"state={state} ({pct:.0f}%){ooo}{sf}")
                else:
                    errors += 1
                    print(f"[{args.machine}] Error #{errors} (total sent={sent})")

                next_tick += interval
                if args.duration > 0 and time.time() - start_wall >= args.duration:
                    break
            else:
                time.sleep(max(0, next_tick - now) * 0.9)

    except KeyboardInterrupt:
        pass

    if mqtt_client is not None:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
    print(f"\n[EDGE] Done. Sent={sent}  Errors={errors}")


if __name__ == "__main__":
    main()
