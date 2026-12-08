"""GET /metrics — Prometheus text format. Needs a Bearer token when FORGE_REQUIRE_AUTH=1."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.core.db import fetchall
from app.ml.baseline import baseline_engine
from app.services import metrics
from app.services.health_service import list_machines

router = APIRouter()


def _label(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


@router.get("/metrics", response_class=PlainTextResponse, summary="Prometheus metrics")
def prometheus() -> PlainTextResponse:
    counts, latency_sum = metrics.snapshot()
    out = ["# HELP forge_ingest_packets_total Ingest packets by result.", "# TYPE forge_ingest_packets_total counter"]
    out += [f'forge_ingest_packets_total{{result="{k}"}} {v}' for k, v in counts.items()]
    out += [
        "# HELP forge_ingest_seconds Time spent handling accepted packets.", "# TYPE forge_ingest_seconds summary",
        f"forge_ingest_seconds_sum {latency_sum:.6f}", f"forge_ingest_seconds_count {counts['accepted']}",
        "# HELP forge_machine_active 1 when the machine's baseline is learned and it is being scored.",
        "# TYPE forge_machine_active gauge",
    ]
    risk = ["# HELP forge_part_risk Risk index (0-100) per scored part.", "# TYPE forge_part_risk gauge"]
    for m in list_machines():
        mid = _label(m["machine_id"])
        out.append(f'forge_machine_active{{machine_id="{mid}"}} {int(m["baseline_state"] == "active")}')
        summary = baseline_engine.get_machine_summary(m["machine_id"], m["baseline_state"], m.get("machine_type"))
        risk += [
            f'forge_part_risk{{machine_id="{mid}",part_id="{_label(p["part_id"])}"}} {p["risk_ema"]}'
            for p in summary["parts"] if p["fitted"]
        ]
    out += risk
    from app.connectors.mqtt_source import get_mqtt

    mqtt = get_mqtt()
    if mqtt is not None:
        st = mqtt.status()
        out += ["# HELP forge_mqtt_messages_total MQTT messages by outcome.", "# TYPE forge_mqtt_messages_total counter"]
        out += [f'forge_mqtt_messages_total{{result="{k}"}} {st[k]}' for k in ("received", "accepted", "rejected", "dropped")]
        out += ["# TYPE forge_mqtt_connected gauge", f"forge_mqtt_connected {int(st['connected'])}"]
    out += ["# HELP forge_alerts_unresolved Unresolved alert episodes.", "# TYPE forge_alerts_unresolved gauge"]
    rows = fetchall(
        "SELECT namur_state, status, COUNT(*) AS n FROM alerts WHERE status != 'resolved' GROUP BY namur_state, status"
    )
    out += [f'forge_alerts_unresolved{{state="{r["namur_state"]}",status="{r["status"]}"}} {r["n"]}' for r in rows]
    return PlainTextResponse("\n".join(out) + "\n", media_type="text/plain; version=0.0.4")
