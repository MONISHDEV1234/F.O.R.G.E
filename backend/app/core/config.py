"""
app/core/config.py — Pydantic v2 settings loaded once at startup.
Every secret comes from the .env file (never hard-coded here).
"""
import os
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


def _export_root_env_defaults() -> None:
    """Populate os.environ from repo-root .env for modules using os.getenv()."""
    if not _ROOT_ENV.is_file():
        return
    for raw_line in _ROOT_ENV.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, val)


_export_root_env_defaults()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ROOT_ENV,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    secret_key: str = "CHANGE-ME-IN-DOT-ENV"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 8

    # Server
    host: str = "127.0.0.1"
    port: int = 8000

    # Database
    db_path: str = "./data/forge.db"

    # Device keys  — stored as "key1:label1,key2:label2"
    device_keys: str = "devkey-sim-001:simulator"

    # ML / stream
    stream_hz: int = 10
    baseline_warmup_samples: int = 600  # 60 s at 10 Hz: one full simulator drift cycle
    risk_ema_alpha: float = 0.25

    # Retention
    retention_raw_hours: int = 24
    retention_1s_days: int = 7          # 1-second telemetry summaries
    risk_history_days: int = 7          # per-part risk trend samples
    risk_history_interval_s: float = 5.0

    # LLM – local
    local_llm_model_path: str = ""
    local_llm_n_ctx: int = 2048
    local_llm_max_tokens: int = 256

    # LLM – cloud
    gemini_api_key: str = ""

    @field_validator("risk_ema_alpha")
    @classmethod
    def _ema_range(cls, v: float) -> float:
        if not 0.0 < v < 1.0:
            raise ValueError("risk_ema_alpha must be in (0, 1)")
        return v

    def parsed_device_keys(self) -> dict[str, str]:
        """Return {key: label} mapping from the env string."""
        result: dict[str, str] = {}
        for pair in self.device_keys.split(","):
            pair = pair.strip()
            if ":" in pair:
                k, label = pair.split(":", 1)
                result[k.strip()] = label.strip()
        return result


settings = Settings()
