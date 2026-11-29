"""
app/connectors/base.py — Abstract connector interface.

Every data source (simulator, replay, CSV, MQTT, edge node) produces
IngestPacket objects and delivers them via the same ingest function.
The ML layer and the ingest router must not know which connector is active.
"""
from __future__ import annotations
import abc
import logging
from app.ingest.schemas import IngestPacket

log = logging.getLogger("forge.connectors")


class BaseConnector(abc.ABC):
    """
    A connector streams telemetry packets into the ingest pipeline.
    Implementations run in a background thread / async task.
    """

    @abc.abstractmethod
    def start(self) -> None:
        """Start the connector (non-blocking; spawns its own thread/task)."""

    @abc.abstractmethod
    def stop(self) -> None:
        """Signal the connector to stop gracefully."""

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Human-readable connector name, e.g. 'simulator', 'csv:filename'."""
