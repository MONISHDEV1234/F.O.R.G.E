"""
routes/admin_routes.py — Admin Management Endpoints
Secured routes for User CRUD and Machine Profile registration.
"""

import os
import json
import logging
from pathlib import Path
from flask import Blueprint, request, jsonify, g
from auth.jwt_handler import require_auth
from database import queries
from services.user_service import _hash_password
from ml_engine.inference import initialize_machine, remove_machine_context
from simulator.generator import remove_live_profile

logger = logging.getLogger("forge.routes.admin")

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


def check_admin():
    if not hasattr(g, "user") or g.user.get("role") != "admin":
        return jsonify({"error": "Admin privilege required."}), 403
    return None


@admin_bp.get("/users")
@require_auth
def list_users():
    err = check_admin()
    if err: 
        return err
    return jsonify(queries.fetch_all_users()), 200


@admin_bp.post("/users")
@require_auth
def create_new_user():
    err = check_admin()
    if err: 
        return err
    
    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")
    role = data.get("role", "operator").strip()

    if not username or not password or role not in ["admin", "engineer", "operator"]:
        return jsonify({"error": "Username, password, and valid role (admin, engineer, operator) are required."}), 400

    existing = queries.fetch_user_by_username(username)
    if existing:
        return jsonify({"error": f"User '{username}' already exists."}), 409

    pwd_hash = _hash_password(password)
    user_id = queries.create_user(username, pwd_hash, role)
    queries.log_audit(int(g.user["sub"]), "create_user", f"Created user {username} with role {role}")
    
    return jsonify({
        "success": True,
        "user": {
            "id": user_id,
            "username": username,
            "role": role
        }
    }), 201


@admin_bp.put("/users/<int:user_id>")
@require_auth
def update_user(user_id: int):
    err = check_admin()
    if err: 
        return err
    
    data = request.get_json(silent=True) or {}
    role = data.get("role", "").strip()
    password = data.get("password", "")

    if not role or role not in ["admin", "engineer", "operator"]:
        return jsonify({"error": "Valid role is required."}), 400

    target_user = queries.fetch_user_by_id(user_id)
    if not target_user:
        return jsonify({"error": "User not found."}), 404

    pwd_hash = _hash_password(password) if password else None
    queries.update_user_role_and_password(user_id, role, pwd_hash)
    queries.log_audit(int(g.user["sub"]), "update_user", f"Updated user ID {user_id} (role: {role}, password_changed: {bool(password)})")
    
    return jsonify({"success": True, "message": "User updated successfully."}), 200


@admin_bp.delete("/users/<int:user_id>")
@require_auth
def delete_user(user_id: int):
    err = check_admin()
    if err: 
        return err

    if int(g.user["sub"]) == user_id:
        return jsonify({"error": "You cannot delete your own admin account."}), 400

    target_user = queries.fetch_user_by_id(user_id)
    if not target_user:
        return jsonify({"error": "User not found."}), 404

    queries.delete_user_by_id(user_id)
    queries.log_audit(int(g.user["sub"]), "delete_user", f"Deleted user {target_user['username']} (ID {user_id})")
    
    return jsonify({"success": True, "message": "User deleted successfully."}), 200


@admin_bp.post("/machines")
@require_auth
def register_machine():
    err = check_admin()
    if err: 
        return err

    data = request.get_json(silent=True) or {}
    machine_id = data.get("machine_id", "").strip()
    name = data.get("name", "").strip()
    m_type = data.get("type", "").strip()
    location = data.get("location", "").strip()

    if not machine_id or not name or not m_type or not location:
        return jsonify({"error": "machine_id, name, type, and location are required."}), 400

    # Ensure profile does not already exist
    profiles_dir = Path(__file__).parent.parent / "simulator" / "profiles"
    for json_file in profiles_dir.glob("*.json"):
        try:
            p = json.loads(json_file.read_text(encoding="utf-8"))
            if p["machine_id"] == machine_id:
                return jsonify({"error": f"Machine with ID '{machine_id}' already registered."}), 409
        except Exception:
            pass

    # Build default profile settings for the new machine
    profile = {
        "machine_id": machine_id,
        "name": name,
        "type": m_type,
        "location": location,
        "rpm": {
            "baseline": 3000,
            "min": 2500,
            "max": 3500,
            "oscillation_amplitude": 50,
            "oscillation_frequency": 0.08,
            "noise_std": 10.0
        },
        "temperature": {
            "baseline": 60.0,
            "min": 45.0,
            "max": 90.0,
            "oscillation_amplitude": 1.5,
            "oscillation_frequency": 0.01,
            "noise_std": 0.3,
            "drift_rate": 0.0004
        },
        "vibration": {
            "baseline": 0.75,
            "min": 0.1,
            "max": 4.0,
            "oscillation_amplitude": 0.1,
            "oscillation_frequency": 0.15,
            "noise_std": 0.04
        },
        "current": {
            "baseline": 11.0,
            "min": 8.0,
            "max": 18.0,
            "oscillation_amplitude": 0.5,
            "oscillation_frequency": 0.05,
            "noise_std": 0.12
        }
    }

    # Save to JSON profile file
    target_file = profiles_dir / f"{machine_id}.json"
    target_file.write_text(json.dumps(profile, indent=2), encoding="utf-8")

    # Warm up ML engine for this machine
    initialize_machine(machine_id, profile)

    queries.log_audit(int(g.user["sub"]), "register_machine", f"Registered machine {name} (ID: {machine_id})")

    return jsonify({
        "success": True,
        "message": f"Machine '{name}' registered successfully.",
        "profile": profile
    }), 201


@admin_bp.delete("/machines/<machine_id>")
@require_auth
def deregister_machine(machine_id: str):
    err = check_admin()
    if err: 
        return err

    profiles_dir = Path(__file__).parent.parent / "simulator" / "profiles"
    target_file = profiles_dir / f"{machine_id}.json"

    if not target_file.exists():
        return jsonify({"error": f"Machine with ID '{machine_id}' is not registered."}), 404

    target_file.unlink()

    # Clean up simulator memory and ML engine context
    remove_live_profile(machine_id)
    remove_machine_context(machine_id)

    queries.log_audit(int(g.user["sub"]), "deregister_machine", f"Deregistered machine ID: {machine_id}")

    return jsonify({"success": True, "message": f"Machine '{machine_id}' deregistered successfully."}), 200


@admin_bp.get("/ml-metrics")
@require_auth
def ml_metrics():
    """Compute per-machine confusion matrix metrics from labeled telemetry data."""

    from database import db
    from simulator.generator import get_all_profiles

    threshold = float(os.getenv("RISK_THRESHOLD_ALERT", "85"))
    profiles = get_all_profiles()
    machine_ids = [p["machine_id"] for p in profiles]

    results = {}
    agg = {"tp": 0, "tn": 0, "fp": 0, "fn": 0, "total_samples": 0}

    # Pre-populate results in case some machine has no telemetry records yet
    for mid in machine_ids:
        results[mid] = {
            "tp": 0, "tn": 0, "fp": 0, "fn": 0,
            "total_samples": 0,
            "accuracy": 0.0,
            "precision": 0.0,
            "recall": 0.0,
            "f1": 0.0,
        }

    try:
        rows = db.fetchall(
            """
            SELECT 
                machine_id,
                SUM(CASE WHEN fault_active IS NOT NULL AND risk_score >= ? THEN 1 ELSE 0 END) AS tp,
                SUM(CASE WHEN fault_active IS NULL AND risk_score < ? THEN 1 ELSE 0 END) AS tn,
                SUM(CASE WHEN fault_active IS NULL AND risk_score >= ? THEN 1 ELSE 0 END) AS fp,
                SUM(CASE WHEN fault_active IS NOT NULL AND risk_score < ? THEN 1 ELSE 0 END) AS fn
            FROM telemetry
            GROUP BY machine_id
            """,
            (threshold, threshold, threshold, threshold)
        )
    except Exception as e:
        logger.error(f"Failed to fetch ML metrics: {e}", exc_info=True)
        return jsonify({"error": "Failed to query telemetry metrics."}), 500

    for row in rows:
        mid = row["machine_id"]
        if mid not in results:
            continue
        tp = row["tp"] or 0
        tn = row["tn"] or 0
        fp = row["fp"] or 0
        fn = row["fn"] or 0
        total = tp + tn + fp + fn

        accuracy  = round((tp + tn) / total * 100, 2) if total > 0 else 0
        precision = round(tp / (tp + fp) * 100, 2) if (tp + fp) > 0 else 0
        recall    = round(tp / (tp + fn) * 100, 2) if (tp + fn) > 0 else 0
        f1        = round(2 * precision * recall / (precision + recall), 2) if (precision + recall) > 0 else 0

        results[mid] = {
            "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "total_samples": total,
            "accuracy": accuracy,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }

        agg["tp"] += tp
        agg["tn"] += tn
        agg["fp"] += fp
        agg["fn"] += fn
        agg["total_samples"] += total

    # Aggregate metrics
    at = agg["total_samples"]
    agg["accuracy"]  = round((agg["tp"] + agg["tn"]) / at * 100, 2) if at > 0 else 0
    agg["precision"] = round(agg["tp"] / (agg["tp"] + agg["fp"]) * 100, 2) if (agg["tp"] + agg["fp"]) > 0 else 0
    agg["recall"]    = round(agg["tp"] / (agg["tp"] + agg["fn"]) * 100, 2) if (agg["tp"] + agg["fn"]) > 0 else 0
    agg["f1"]        = round(2 * agg["precision"] * agg["recall"] / (agg["precision"] + agg["recall"]), 2) if (agg["precision"] + agg["recall"]) > 0 else 0

    return jsonify({
        "threshold": threshold,
        "machines": results,
        "aggregate": agg,
    }), 200
