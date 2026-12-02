"""Data models for the Phase 6 Virtual Sensor Laboratory."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

FAULT_TYPES: tuple[str, ...] = (
    "healthy",
    "inner_race",
    "outer_race",
    "ball_defect",
    "shaft_imbalance",
    "misalignment",
    "mechanical_looseness",
    "transient_shock",
)

FAILURE_TYPES: tuple[str, ...] = (
    "disconnect",
    "missing_samples",
    "delayed_packet",
    "duplicate_ts",
    "out_of_order",
    "excessive_noise",
    "stuck_sensor",
    "non_finite",
)


@dataclass
class FaultConfig:
    """Configurable synthetic fault injection."""

    fault_type: str = "healthy"
    onset_s: float = 0.0
    duration_s: float | None = None
    severity: float = 0.0          # 0.0 (none) to 1.0+ (severe)
    ramp_s: float = 0.0            # 0.0 = sudden onset; >0 = gradual linear ramp
    affected_sensor: str = "spindle"
    affected_axis: int = 0
    seed: int = 42

    def __post_init__(self) -> None:
        if self.fault_type not in FAULT_TYPES:
            raise ValueError(f"Unsupported fault_type '{self.fault_type}'. Valid: {FAULT_TYPES}")
        if self.severity < 0.0:
            raise ValueError("severity must be >= 0.0")


@dataclass
class OperatingTransition:
    """Piecewise-linear operating condition change (RPM and/or load)."""

    start_s: float
    end_s: float
    target_rpm: float | None = None
    target_load: float | None = None
    restore_after_s: float | None = None
    restore_duration_s: float = 2.0


@dataclass
class SensorFailureConfig:
    """Configurable sensor-level failure event."""

    failure_type: str
    start_s: float
    duration_s: float = 2.0
    affected_channels: tuple[str, ...] = ("spindle_vib_rms",)
    noise_multiplier: float = 8.0
    delay_s: float = 0.5
    hard_ooo_lag_s: float = 35.0
    non_finite_value: str = "nan"  # "nan" | "inf" | "-inf"

    def __post_init__(self) -> None:
        if self.failure_type not in FAILURE_TYPES:
            raise ValueError(f"Unsupported failure_type '{self.failure_type}'. Valid: {FAILURE_TYPES}")


@dataclass
class VirtualMachineConfig:
    """Configuration for a single virtual rotating machine."""

    machine_id: str
    machine_name: str = "Virtual CNC Mill"
    device_id: str = "vlab_node_01"
    rpm: float = 3200.0
    load: float = 0.5                  # normalized [0.0, 1.5]
    sample_hz: float = 10.0            # telemetry packet rate (Hz)
    internal_fs_hz: float = 2048.0     # internal waveform synthesis rate (Hz)
    axes: int = 1                      # 1..3 measurement axes
    noise_level: float = 0.02
    baseline_amplitude: float = 0.30
    operating_state: str = "running"   # "running" | "idle" | "stopped"
    drift_per_min: float = 0.0         # slow baseline amplitude drift per minute
    seed: int = 42
    noise_seed: int | None = None
    phase_seed: int | None = None
    fault_seed: int | None = None
    faults: list[FaultConfig] = field(default_factory=list)
    transitions: list[OperatingTransition] = field(default_factory=list)
    sensor_failures: list[SensorFailureConfig] = field(default_factory=list)


@dataclass
class GeneratedPacket:
    """Single generated telemetry packet + ground-truth metadata (never sent to /api/ingest)."""

    machine_id: str
    device_id: str
    ts: float
    seq: int
    elapsed_s: float
    channels: dict[str, float]
    ground_truth_fault: str
    ground_truth_severity: float
    active_failures: list[str] = field(default_factory=list)
    rpm: float = 0.0
    load: float = 0.0

    def to_ingest_payload(self) -> dict[str, Any]:
        """Exact JSON payload expected by POST /api/ingest."""
        return {
            "machine_id": self.machine_id,
            "device_id": self.device_id,
            "ts": self.ts,
            "channels": self.channels,
        }


@dataclass
class RunSummary:
    """Machine-readable run summary separating ground truth from API and model outputs."""

    scenario_name: str
    seed: int
    start_time_iso: str
    end_time_iso: str
    duration_s: float
    target_rate_hz: float
    machine_ids: list[str]
    generated_packets: int
    submitted_packets: int
    accepted_packets: int
    rejected_packets: int
    transmission_errors: int
    queue_high_water_mark: int
    latency_avg_ms: float
    latency_p95_ms: float
    latency_max_ms: float
    cpu_pct_of_1_core: float
    rss_mb: float
    injected_faults: list[dict[str, Any]]
    sensor_failures: list[dict[str, Any]]
    status_code_counts: dict[str, int]
    model_outputs: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    generation_duration_s: float = 0.0
    queue_drain_duration_s: float = 0.0
    queue_depth_after_gen: int = 0
    final_queue_depth: int = 0
    latency_p50_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
