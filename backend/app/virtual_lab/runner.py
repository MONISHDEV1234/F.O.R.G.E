"""
Bounded-queue /api/ingest transmission runner for the Virtual Sensor Laboratory.

All telemetry travels through FORGE's real POST /api/ingest endpoint (HTTP or
FastAPI TestClient). Uses explicit blocking backpressure on a bounded Queue so
packets are never silently dropped.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import queue
import resource
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import numpy as np

from app.virtual_lab.models import GeneratedPacket, RunSummary, VirtualMachineConfig
from app.virtual_lab.signals import VirtualMachineGenerator


class VirtualLabRunner:
    """Runs one or more VirtualMachineGenerators against POST /api/ingest."""

    def __init__(
        self,
        configs: list[VirtualMachineConfig],
        *,
        scenario_name: str = "custom",
        seed: int = 42,
        endpoint: str = "http://127.0.0.1:8000",
        device_key: str = "devkey-sim-001",
        client: Any = None,
        queue_maxsize: int = 256,
        request_timeout_s: float = 5.0,
        start_ts: float = 1764000000.0,
    ) -> None:
        self.configs = list(configs)
        self.scenario_name = scenario_name
        self.seed = seed
        self.endpoint = endpoint.rstrip("/")
        self.device_key = device_key
        self.client = client
        self.queue_maxsize = max(1, queue_maxsize)
        self.request_timeout_s = request_timeout_s
        self.start_ts = start_ts
        self._stop_event = threading.Event()

    def stop(self) -> None:
        """Signal an active run to stop cleanly."""
        self._stop_event.set()

    def _post_ingest(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any] | str]:
        if self.client is not None:
            resp = self.client.post(
                "/api/ingest",
                content=json.dumps(payload, allow_nan=True),
                headers={"X-Device-Key": self.device_key, "Content-Type": "application/json"},
            )
            try:
                body = resp.json()
            except Exception:
                body = resp.text
            return resp.status_code, body

        data = json.dumps(payload, allow_nan=True).encode("utf-8")
        req = urllib.request.Request(
            f"{self.endpoint}/api/ingest",
            data=data,
            headers={"X-Device-Key": self.device_key, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.request_timeout_s) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read().decode("utf-8"))
            except Exception:
                body = str(exc)
            return exc.code, body

    def _get_machine_summary(self, machine_id: str) -> dict[str, Any] | None:
        try:
            if self.client is not None:
                r = self.client.get(f"/api/machines/{machine_id}")
                return r.json() if r.status_code == 200 else None
            with urllib.request.urlopen(f"{self.endpoint}/api/machines/{machine_id}", timeout=self.request_timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8")) if resp.status == 200 else None
        except Exception:
            return None

    def run(
        self,
        duration_s: float = 10.0,
        *,
        realtime: bool = False,
        poll_model_outputs: bool = True,
    ) -> RunSummary:
        """
        Execute the configured virtual machines for `duration_s` and return a RunSummary.
        When `realtime=False`, generates and submits at full speed without sleeping.
        """
        self._stop_event.clear()
        start_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cpu0 = time.process_time()
        wall0 = time.perf_counter()

        # One queue and one consumer per machine. A shared queue let two consumers ingest the same
        # machine's packets concurrently, so they arrived out of order (over 1,000 per 30 five-machine
        # runs), which a real device never does and which made multi-machine tests flaky.
        queues: dict[str, queue.Queue[GeneratedPacket | None]] = {
            cfg.machine_id: queue.Queue(maxsize=self.queue_maxsize) for cfg in self.configs
        }
        lock = threading.Lock()
        hwm = 0
        generated = 0
        submitted = 0
        accepted = 0
        rejected = 0
        tx_errors = 0
        latencies_ms: list[float] = []
        status_counts: dict[str, int] = {}

        def _record_hwm() -> None:
            nonlocal hwm
            sz = sum(qq.qsize() for qq in queues.values())
            if sz > hwm:
                hwm = sz

        def producer(cfg: VirtualMachineConfig) -> None:
            nonlocal generated
            gen = VirtualMachineGenerator(cfg, start_ts=self.start_ts)
            n_steps = max(1, int(round(duration_s * cfg.sample_hz)))
            interval = 1.0 / max(0.1, cfg.sample_hz)
            for _ in range(n_steps):
                if self._stop_event.is_set():
                    break
                t_step = time.perf_counter()
                pkt = gen.next_packet()
                if pkt is not None:
                    with lock:
                        generated += 1
                    # Explicit blocking backpressure: never silently drop packets
                    queues[cfg.machine_id].put(pkt, block=True)
                    with lock:
                        _record_hwm()
                if realtime:
                    rem = interval - (time.perf_counter() - t_step)
                    if rem > 0:
                        time.sleep(rem)

        def consumer(q: queue.Queue) -> None:
            nonlocal submitted, accepted, rejected, tx_errors
            while True:
                pkt = q.get(block=True)
                if pkt is None:
                    q.task_done()
                    break
                t_req = time.perf_counter()
                try:
                    code, _ = self._post_ingest(pkt.to_ingest_payload())
                    dt_ms = (time.perf_counter() - t_req) * 1000.0
                    with lock:
                        submitted += 1
                        latencies_ms.append(dt_ms)
                        k = str(code)
                        status_counts[k] = status_counts.get(k, 0) + 1
                        if code == 200:
                            accepted += 1
                        else:
                            rejected += 1
                except Exception:
                    with lock:
                        submitted += 1
                        tx_errors += 1
                        status_counts["error"] = status_counts.get("error", 0) + 1
                finally:
                    q.task_done()

        c_threads = [threading.Thread(target=consumer, args=(qq,), daemon=True) for qq in queues.values()]
        for ct in c_threads:
            ct.start()

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(self.configs)) as pool:
            futs = [pool.submit(producer, cfg) for cfg in self.configs]
            for f in futs:
                f.result()

        gen_s = max(0.0, time.perf_counter() - wall0)
        q_depth_after_gen = sum(qq.qsize() for qq in queues.values())
        drain_t0 = time.perf_counter()
        for qq in queues.values():
            qq.put(None, block=True)
        for qq in queues.values():
            qq.join()
        drain_s = max(0.0, time.perf_counter() - drain_t0)
        final_q_depth = sum(qq.qsize() for qq in queues.values())
        for ct in c_threads:
            ct.join(timeout=2.0)

        wall_s = max(1e-6, time.perf_counter() - wall0)
        cpu_s = time.process_time() - cpu0
        end_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

        model_outputs: dict[str, Any] = {}
        if poll_model_outputs:
            for cfg in self.configs:
                summary = self._get_machine_summary(cfg.machine_id)
                if summary is not None:
                    model_outputs[cfg.machine_id] = {
                        "baseline_state": summary.get("baseline_state"),
                        "overall_risk": summary.get("overall_risk"),
                        "namur_code": summary.get("namur_code"),
                        "namur_label": summary.get("namur_label"),
                    }

        la = np.array(latencies_ms, dtype=np.float64) if latencies_ms else np.array([0.0])
        rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
        target_hz = sum(c.sample_hz for c in self.configs)

        injected_faults = [
            {
                "machine_id": c.machine_id,
                "fault_type": f.fault_type,
                "onset_s": f.onset_s,
                "duration_s": f.duration_s,
                "severity": f.severity,
            }
            for c in self.configs
            for f in c.faults
        ]
        sensor_failures = [
            {
                "machine_id": c.machine_id,
                "failure_type": sf.failure_type,
                "start_s": sf.start_s,
                "duration_s": sf.duration_s,
                "affected_channels": list(sf.affected_channels),
            }
            for c in self.configs
            for sf in c.sensor_failures
        ]

        return RunSummary(
            scenario_name=self.scenario_name,
            seed=self.seed,
            start_time_iso=start_iso,
            end_time_iso=end_iso,
            duration_s=round(wall_s, 4),
            target_rate_hz=round(target_hz, 2),
            machine_ids=[c.machine_id for c in self.configs],
            generated_packets=generated,
            submitted_packets=submitted,
            accepted_packets=accepted,
            rejected_packets=rejected,
            transmission_errors=tx_errors,
            queue_high_water_mark=hwm,
            latency_avg_ms=round(float(la.mean()), 2),
            latency_p50_ms=round(float(np.percentile(la, 50)), 2),
            latency_p95_ms=round(float(np.percentile(la, 95)), 2),
            latency_max_ms=round(float(la.max()), 2),
            generation_duration_s=round(gen_s, 4),
            queue_drain_duration_s=round(drain_s, 4),
            queue_depth_after_gen=q_depth_after_gen,
            final_queue_depth=final_q_depth,
            cpu_pct_of_1_core=round((cpu_s / wall_s) * 100.0, 1),
            rss_mb=rss_mb,
            injected_faults=injected_faults,
            sensor_failures=sensor_failures,
            status_code_counts=status_counts,
            model_outputs=model_outputs,
            config={
                "realtime": realtime,
                "queue_maxsize": self.queue_maxsize,
                "endpoint": self.endpoint if self.client is None else "in-process-testclient",
            },
        )
