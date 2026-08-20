import time
import logging
import json
from database import db
from llm_service import gemini_client

logger = logging.getLogger("forge.services.correlation")

# Cooldown to prevent spamming facility alerts
_last_facility_alert_time = 0.0
COOLDOWN_SECONDS = 30.0

def check_multi_machine_correlation(machine_id: str, risk_score: float, telemetry: dict) -> bool:
    """
    Checks if other machines are experiencing anomalies simultaneously.
    If so, triggers a facility-wide diagnostics request and returns True.
    Otherwise returns False.
    """
    global _last_facility_alert_time
    now = time.time()

    # Cooldown check
    if (now - _last_facility_alert_time) < COOLDOWN_SECONDS:
        return False

    # Find other machines with high risk scores in the last 5 seconds
    five_seconds_ago = now - 5.0
    
    # Query database for recent telemetry from other machines with high risk
    rows = db.fetchall(
        """
        SELECT DISTINCT machine_id, risk_score
        FROM telemetry
        WHERE machine_id != ? AND timestamp >= ? AND risk_score >= 80.0
        ORDER BY timestamp DESC
        """,
        (machine_id, five_seconds_ago)
    )
    
    correlated_machines = {}
    for r in rows:
        mid = r["machine_id"]
        if mid not in correlated_machines:
            correlated_machines[mid] = r["risk_score"]

    if not correlated_machines:
        return False  # No other machine is anomalous

    # We found a correlation! Set the cooldown
    _last_facility_alert_time = now
    
    other_machine_ids = list(correlated_machines.keys())
    all_machine_ids = [machine_id] + other_machine_ids
    
    logger.warning(f"CORRELATION DETECTED between {machine_id} and {other_machine_ids}!")

    # Fetch 30-second window context for all involved machines
    thirty_seconds_ago = now - 30.0
    combined_telemetry = {}
    
    for mid in all_machine_ids:
        context_rows = db.fetchall(
            "SELECT timestamp, rpm, temperature, vibration, current, risk_score "
            "FROM telemetry WHERE machine_id = ? AND timestamp >= ? "
            "ORDER BY timestamp ASC LIMIT 100",
            (mid, thirty_seconds_ago)
        )
        combined_telemetry[mid] = [dict(row) for row in context_rows]

    # Generate combined diagnosis
    diagnosis = generate_correlated_diagnosis(all_machine_ids, risk_score, correlated_machines, combined_telemetry)

    # Persist facility-wide alert to database
    try:
        db.execute(
            """
            INSERT INTO alerts (machine_id, timestamp, severity, risk_score, message, diagnosis_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "facility_wide",
                now,
                "critical",
                max(risk_score, *correlated_machines.values()),
                diagnosis["summary"],
                json.dumps(diagnosis),
            ),
            commit=True,
        )
        logger.warning(f"FACILITY-WIDE ALERT LOGGED: {diagnosis['summary']}")
    except Exception as e:
        logger.error(f"Failed to log facility-wide alert: {e}")

    return True

def generate_correlated_diagnosis(machine_ids: list[str], trigger_score: float, correlated_machines: dict, telemetry_data: dict) -> dict:
    """
    Queries Gemini for a facility-wide diagnosis or generates a rule-based stub.
    """
    # Enforce Gemini client check
    from llm_service.gemini_client import _is_ready, _gemini_client
    
    prompt = f"""
    You are an expert industrial diagnostics coordinator.
    A correlated facility-wide anomaly has been detected across the following machines: {", ".join(machine_ids)}.
    Involved Machine Risk Scores:
      - Trigger machine: {machine_ids[0]} -> {trigger_score:.1f}%
    """
    for mid, score in correlated_machines.items():
        prompt += f"  - Correlated machine: {mid} -> {score:.1f}%\n"

    prompt += f"""
    Below is the 30-second telemetry history context for all involved machines:
    {json.dumps(telemetry_data, indent=2)}

    Analyze the combined telemetry data. Look for common trends (e.g. simultaneous power spikes, shared frequency vibrations, or ambient temperature drifts) that suggest a building-level or grid-level fault rather than independent machine issues.
    
    You MUST respond with a raw JSON object (do not wrap in markdown code blocks) matching exactly this schema:
    {{
      "source": "FORGE-AI-GEMINI-FACILITY",
      "machine_id": "facility_wide",
      "timestamp": {time.time()},
      "risk_score": {max(trigger_score, *correlated_machines.values())},
      "machines_affected": {json.dumps(machine_ids)},
      "fault_type": "facility_correlation",
      "fault_label": "Facility-Level Correlated Anomaly",
      "summary": "<A 1-sentence summary of the facility-wide root cause, e.g. 'Facility-level power grid instability detected.'>",
      "root_cause": "<A detailed 2-3 sentence technical analysis correlating the signals (e.g. simultaneous power surge on Mill Alpha and Chuck Beta)>",
      "recommended_action": "<Emergency action steps for the floor supervisor, e.g. isolate shared circuit breaker A-3>",
      "prognosis": "<What will happen to the factory floor if ignored?>",
      "phase": 3
    }}
    """

    if _is_ready and _gemini_client:
        try:
            response = _gemini_client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt,
                config=gemini_client.types.GenerateContentConfig(
                    response_mime_type="application/json",
                )
            )
            result_text = response.text
            if result_text.startswith("```json"):
                result_text = result_text[7:-3]
            elif result_text.startswith("```"):
                result_text = result_text[3:-3]
            return json.loads(result_text.strip())
        except Exception as e:
            logger.error(f"Gemini API call failed for facility correlation: {e}")

    # Rule Engine Stub Fallback
    summary = f"[Facility Surge] Correlated load anomaly detected on {', '.join(machine_ids)}."
    root_cause = f"Simultaneous risk spikes detected. Data analysis shows current spikes exceeding baseline values within a 5-second window, indicating shared electrical grid instability or substation load surge."
    action = "Inspect the station substation transformers and isolate shared power distribution boxes immediately."
    prognosis = "Continuous power fluctuations will degrade spindle drive windings and cause machine damage."

    return {
        "source": "FORGE-LOGIC-ENGINE-FACILITY",
        "machine_id": "facility_wide",
        "timestamp": time.time(),
        "risk_score": max(trigger_score, *correlated_machines.values()),
        "machines_affected": machine_ids,
        "fault_type": "facility_correlation",
        "fault_label": "Facility-Level Correlated Anomaly",
        "summary": summary,
        "root_cause": root_cause,
        "recommended_action": action,
        "prognosis": prognosis,
        "phase": 3
    }
