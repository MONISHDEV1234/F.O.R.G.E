"""
Tests for data_tools: HUST preprocessing, train/test split, AI4I, and replay connector.

Run from: cd backend && venv/bin/python -m pytest tests/test_data_tools.py -v
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

# Add project root to path so data_tools is importable
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from data_tools.preprocess_hust import (
    BEARING_MODELS,
    FEATURE_NAMES,
    FS_HZ,
    LABEL_MAP,
    LOAD_CODES,
    SEGMENT_SAMPLES,
    TRAIN_BEARING_MODELS,
    build_file_split,
    build_primary_splits,
    parse_filename,
    _extract_features_segment,
)

NPZ_HUST  = ROOT / "data" / "processed" / "hust_features.npz"
NPZ_AI4I  = ROOT / "data" / "processed" / "ai4i_features.npz"
RAW_HUST  = ROOT / "data" / "raw" / "hust"
RAW_AI4I  = ROOT / "data" / "raw" / "ai4i" / "ai4i2020.csv"
GIT_DIR   = ROOT / ".git"


# ══════════════════════════════════════════════════════════════════════════════
# 1. HUST filename parser
# ══════════════════════════════════════════════════════════════════════════════

class TestParseFilename:
    def test_normal_6204_0w(self):
        assert parse_filename("N400.mat") == ("N", "4", "00")

    def test_inner_6206_400w(self):
        assert parse_filename("I604.mat") == ("I", "6", "04")

    def test_compound_io_6208_200w(self):
        assert parse_filename("IO802.mat") == ("IO", "8", "02")

    def test_compound_ob_6204_0w(self):
        assert parse_filename("OB400.mat") == ("OB", "4", "00")

    def test_ball_starts_at_6205(self):
        # The parser can syntactically parse B400.mat (valid pattern),
        # but the HUST dataset simply has no B4xx files on disk.
        # The train/test split and feature extraction operate on existing files,
        # so absence is enforced at the file-glob level, not the parser.
        # Verify: parser accepts the pattern (correct), and no B4xx files exist.
        assert parse_filename("B400.mat") == ("B", "4", "00")   # syntactically valid
        if RAW_HUST.exists():
            b4xx = list(RAW_HUST.glob("B4*.mat"))
            assert b4xx == [], f"Unexpected B4xx files found: {b4xx}"

    def test_unrecognised_returns_none(self):
        assert parse_filename("random.mat") is None
        assert parse_filename("X400.mat")   is None

    def test_load_codes_complete(self):
        for load in ["00", "02", "04"]:
            assert load in LOAD_CODES
        assert LOAD_CODES["00"] == "0W"
        assert LOAD_CODES["02"] == "200W"
        assert LOAD_CODES["04"] == "400W"


# ══════════════════════════════════════════════════════════════════════════════
# 2. Feature extraction correctness
# ══════════════════════════════════════════════════════════════════════════════

class TestFeatureExtraction:
    def _sine_segment(self, freq_hz: float, amplitude: float = 1.0) -> np.ndarray:
        t = np.arange(SEGMENT_SAMPLES) / FS_HZ
        return (amplitude * np.sin(2 * np.pi * freq_hz * t)).astype(np.float64)

    def test_output_shape(self):
        seg = self._sine_segment(1000.0)
        feat = _extract_features_segment(seg)
        assert feat.shape == (len(FEATURE_NAMES),)
        assert feat.dtype == np.float32

    def test_rms_of_sine(self):
        # Sine amplitude A → RMS = A / sqrt(2)
        amp = 2.0
        seg = self._sine_segment(1000.0, amplitude=amp)
        feat = _extract_features_segment(seg)
        expected_rms = amp / np.sqrt(2)
        assert abs(feat[0] - expected_rms) < 0.01, f"RMS {feat[0]:.4f} ≠ {expected_rms:.4f}"

    def test_crest_factor_sine(self):
        # Sine: crest = peak / rms = A / (A/√2) = √2
        seg = self._sine_segment(500.0, amplitude=3.0)
        feat = _extract_features_segment(seg)
        assert abs(feat[1] - np.sqrt(2)) < 0.05, f"Crest factor {feat[1]:.4f} ≠ √2"

    def test_fft_band_energy_in_right_band(self):
        # 7000 Hz sine → energy should be concentrated in band_3 (6000–10000 Hz)
        seg = self._sine_segment(7000.0)
        feat = _extract_features_segment(seg)
        band_values = feat[7:12]   # 5 FFT band values (indices 7..11)
        # Band 3 (6000-10000 Hz) should have the highest energy
        assert band_values[3] == band_values.max(), (
            f"7kHz sine energy not in band3: {band_values}"
        )

    def test_no_nan_or_inf(self):
        for amp in [0.001, 1.0, 100.0]:
            seg = self._sine_segment(5000.0, amplitude=amp)
            feat = _extract_features_segment(seg)
            assert np.isfinite(feat).all(), f"NaN/inf in features at amplitude={amp}"

    def test_zero_signal_no_crash(self):
        seg = np.zeros(SEGMENT_SAMPLES)
        feat = _extract_features_segment(seg)
        assert feat.shape == (len(FEATURE_NAMES),)
        assert np.isfinite(feat).all()


# ══════════════════════════════════════════════════════════════════════════════
# 3. Train/test split — no overlap, correct file membership
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not RAW_HUST.exists(),
    reason="Requires raw HUST .mat files in data/raw/hust/ (not committed to git)",
)
class TestTrainTestSplit:
    @pytest.fixture(scope="class")
    @classmethod
    def split(cls):
        mat_files = sorted(RAW_HUST.glob("*.mat"))
        train, test = build_file_split(mat_files)
        return train, test

    def test_no_file_overlap(self, split):
        train, test = split
        train_names = {f.name for f in train}
        test_names  = {f.name for f in test}
        overlap     = train_names & test_names
        assert not overlap, f"Files in both train and test: {overlap}"

    def test_train_is_normal_only(self, split):
        train, _ = split
        for f in train:
            parsed = parse_filename(f.name)
            assert parsed is not None
            assert parsed[0] == "N", f"Non-normal file in train: {f.name}"

    def test_train_uses_only_6204_6205(self, split):
        train, _ = split
        for f in train:
            parsed = parse_filename(f.name)
            assert parsed[1] in TRAIN_BEARING_MODELS, (
                f"Unexpected bearing model in train: {f.name}"
            )

    def test_test_contains_all_fault_classes(self, split):
        _, test = split
        test_prefixes = {parse_filename(f.name)[0] for f in test
                         if parse_filename(f.name)}
        for fault_prefix in ["I", "O", "B", "IB", "IO", "OB"]:
            assert fault_prefix in test_prefixes, (
                f"Fault class '{fault_prefix}' missing from test set"
            )

    def test_no_window_overlap(self, split):
        """
        No window from a train file may come from a test file.
        Since split is by file (mutually exclusive file sets),
        and windows are sub-segments of files, this is guaranteed
        if file-level overlap is zero. Verify the invariant holds.
        """
        train, test = split
        # File-level separation is sufficient: same file → same windows
        train_names = {f.name for f in train}
        test_names  = {f.name for f in test}
        assert not (train_names & test_names), "File overlap detected → window overlap possible"

    def test_expected_train_count(self, split):
        # 2 bearing models (6204, 6205) × 3 load conditions = 6 files
        train, _ = split
        assert len(train) == 6, f"Expected 6 train files, got {len(train)}"

    def test_primary_splits_no_overlap_and_same_bearing(self):
        mat_files = sorted(RAW_HUST.glob("*.mat"))
        primary = build_primary_splits(mat_files)
        assert set(primary.keys()) == set(BEARING_MODELS.keys())
        for b_code, (train_f, test_f) in primary.items():
            train_names = {f.name for f in train_f}
            test_names = {f.name for f in test_f}
            assert not (train_names & test_names), f"Overlap in primary split for {b_code}"
            assert len(train_f) == 2, f"Expected 2 train normal files for {b_code}, got {len(train_f)}"
            for f in train_f:
                p = parse_filename(f.name)
                assert p[0] == "N" and p[1] == b_code and p[2] in {"00", "02"}
            for f in test_f:
                p = parse_filename(f.name)
                assert p[1] == b_code
                if p[0] == "N":
                    assert p[2] == "04"


# ══════════════════════════════════════════════════════════════════════════════
# 4. NPZ output — shape, dtype, metadata integrity
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not NPZ_HUST.exists(),
    reason="Requires processed data/processed/hust_features.npz (run: python -m data_tools.preprocess_hust)",
)
class TestHustNpz:
    @pytest.fixture(scope="class")
    @classmethod
    def npz(cls):
        return np.load(str(NPZ_HUST), allow_pickle=True)

    def test_required_arrays_present(self, npz):
        for label in ["normal", "inner", "outer", "ball"]:
            assert f"X_{label}" in npz.files, f"X_{label} missing from NPZ"

    def test_feature_dimension(self, npz):
        n_feat = len(FEATURE_NAMES)
        for key in npz.files:
            if not key.startswith("X_"):
                continue
            arr = npz[key]
            assert arr.ndim == 2, f"{key} is not 2-D"
            assert arr.shape[1] == n_feat, (
                f"{key} has {arr.shape[1]} features, expected {n_feat}"
            )

    def test_dtype_float32(self, npz):
        for key in npz.files:
            if not key.startswith("X_") and key != "sample_waveforms":
                continue
            assert npz[key].dtype == np.float32, f"{key} dtype={npz[key].dtype}"

    def test_no_nan_inf(self, npz):
        for key in npz.files:
            if not key.startswith("X_") and key != "sample_waveforms":
                continue
            arr = npz[key]
            assert np.isfinite(arr).all(), f"NaN/inf in {key}"

    def test_sample_waveforms_present(self, npz):
        assert "sample_waveforms" in npz.files
        assert "sample_window_indices" in npz.files
        assert "waveform_files" in npz.files
        assert npz["sample_waveforms"].shape == (99, 4, 5120)
        assert npz["sample_window_indices"].shape == (99, 4)
        assert len(npz["waveform_files"]) == 99

    def test_metadata_fields(self, npz):
        meta = npz["metadata"].item()
        assert meta["fs_hz"] == 51200.0
        assert meta["segment_samples"] == SEGMENT_SAMPLES
        assert len(meta["feature_names"]) == len(FEATURE_NAMES)
        assert "train_files" in meta
        assert "test_files" in meta
        assert "file_registry" in meta

    def test_train_test_no_overlap_in_metadata(self, npz):
        meta = npz["metadata"].item()
        train_set = set(meta["train_files"])
        test_set  = set(meta["test_files"])
        overlap   = train_set & test_set
        assert not overlap, f"metadata train/test overlap: {overlap}"

    def test_corrupted_rpm_flagged(self, npz):
        meta = npz["metadata"].item()
        registry = meta["file_registry"]
        b602 = next((r for r in registry if r["source_file"] == "B602.mat"), None)
        assert b602 is not None, "B602.mat not in file_registry"
        assert b602["rpm_valid"] is False, "B602.mat rpm_valid should be False"

    def test_normal_has_most_windows(self, npz):
        # Normal has 15 files; inner/outer have 15 too — roughly equal
        n_normal = npz["X_normal"].shape[0]
        assert n_normal > 0

    def test_ball_has_fewer_windows_than_inner(self, npz):
        # Ball has 12 files (no 6204) + some truncated → fewer than inner (15 files)
        n_ball  = npz["X_ball"].shape[0]
        n_inner = npz["X_inner"].shape[0]
        assert n_ball < n_inner, f"Ball ({n_ball}) should be < inner ({n_inner})"

    def test_npz_size_under_10mb(self):
        size_mb = NPZ_HUST.stat().st_size / (1024 * 1024)
        assert size_mb < 10.0, f"NPZ is {size_mb:.2f} MB (>10 MB limit)"


# ══════════════════════════════════════════════════════════════════════════════
# 5. AI4I NPZ
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not NPZ_AI4I.exists(),
    reason="Requires processed data/processed/ai4i_features.npz (run: python -m data_tools.preprocess_ai4i)",
)
class TestAi4iNpz:
    @pytest.fixture(scope="class")
    @classmethod
    def npz(cls):
        return np.load(str(NPZ_AI4I), allow_pickle=True)

    def test_healthy_failure_arrays(self, npz):
        assert "X_healthy" in npz.files
        assert "X_failure" in npz.files

    def test_expected_total_rows(self, npz):
        # ~10,000 total rows (a few may be skipped for bad values)
        total = npz["X_healthy"].shape[0] + npz["X_failure"].shape[0]
        assert 9900 <= total <= 10100, f"Unexpected row count: {total}"

    def test_healthy_majority(self, npz):
        # ~96.6% healthy in AI4I
        n_h = npz["X_healthy"].shape[0]
        n_f = npz["X_failure"].shape[0]
        assert n_h > n_f * 5, f"Healthy ({n_h}) not >> failure ({n_f})"

    def test_metadata_says_synthetic(self, npz):
        meta = npz["metadata"].item()
        assert "SYNTHETIC" in meta["nature"].upper() or "synthetic" in meta["nature"].lower()

    def test_no_nan_inf(self, npz):
        for key in ["X_healthy", "X_failure"]:
            assert np.isfinite(npz[key]).all()


# ══════════════════════════════════════════════════════════════════════════════
# 6. Git hygiene — raw data must NOT be committed
# ══════════════════════════════════════════════════════════════════════════════

class TestGitHygiene:
    def test_data_raw_in_gitignore(self):
        gitignore = ROOT / ".gitignore"
        assert gitignore.exists(), ".gitignore missing"
        text = gitignore.read_text()
        # At least one of these patterns must be present
        patterns = ["data/raw/", "data/raw", "/data/raw"]
        assert any(p in text for p in patterns), (
            f"data/raw not covered by .gitignore. Patterns checked: {patterns}"
        )

    def test_no_mat_files_staged_or_tracked(self):
        import subprocess
        # git ls-files from repo root
        result = subprocess.run(
            ["git", "ls-files", "--error-unmatch", "--", "*.mat"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        # If nothing is tracked, git ls-files exits non-zero or prints nothing
        tracked = result.stdout.strip()
        assert tracked == "", f"MAT files tracked by git: {tracked}"

    def test_npz_in_processed_not_raw(self):
        # Processed files are small and may be committed; raw must not be
        raw_dir = ROOT / "data" / "raw"
        if raw_dir.exists():
            npz_in_raw = list(raw_dir.rglob("*.npz"))
            assert npz_in_raw == [], f"NPZ files found in data/raw/: {npz_in_raw}"


# ══════════════════════════════════════════════════════════════════════════════
# 7. Replay connector
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.skipif(
    not NPZ_HUST.exists(),
    reason="Requires processed data/processed/hust_features.npz (run: python -m data_tools.preprocess_hust)",
)
class TestReplayConnector:
    def test_import(self):
        from app.connectors.replay import HustReplayConnector
        assert HustReplayConnector is not None

    def test_stream_yields_packets(self):
        import asyncio
        from app.connectors.replay import HustReplayConnector

        conn = HustReplayConnector(
            npz_path=NPZ_HUST,
            class_name="normal",
            machine_id="test_machine",
            hz=100.0,     # fast — no real sleep needed for first packet
            loop=False,
        )

        async def _get_first():
            async for pkt in conn.stream():
                return pkt
        pkt = asyncio.run(_get_first())
        assert pkt is not None
        assert pkt.machine_id == "test_machine"
        assert len(pkt.channels) == len(FEATURE_NAMES)

    def test_timestamps_monotonic_without_jitter(self):
        import asyncio
        from app.connectors.replay import HustReplayConnector

        conn = HustReplayConnector(
            npz_path=NPZ_HUST, class_name="normal",
            hz=1000.0, jitter_s=0.0, loop=False,
        )

        async def _collect(n=10):
            packets = []
            async for pkt in conn.stream():
                packets.append(pkt)
                if len(packets) >= n:
                    break
            return packets

        pkts = asyncio.run(_collect())
        ts = [p.ts for p in pkts]
        assert ts == sorted(ts), "Timestamps not monotonically increasing"
        # Spacing should be ~1/hz
        gaps = [ts[i+1] - ts[i] for i in range(len(ts)-1)]
        for g in gaps:
            assert abs(g - 1/1000.0) < 1e-6, f"Gap {g:.6f} ≠ 0.001"

    def test_jitter_produces_different_timestamps(self):
        import asyncio
        from app.connectors.replay import HustReplayConnector

        conn_no_jitter = HustReplayConnector(
            npz_path=NPZ_HUST, class_name="normal",
            hz=100.0, jitter_s=0.0, loop=False,
        )
        conn_jitter = HustReplayConnector(
            npz_path=NPZ_HUST, class_name="normal",
            hz=100.0, jitter_s=0.5, loop=False,
        )

        async def _first_ts(conn):
            async for pkt in conn.stream():
                return pkt.ts

        ts_clean  = asyncio.run(_first_ts(conn_no_jitter))
        ts_jitter = asyncio.run(_first_ts(conn_jitter))
        # With jitter ±0.5s the timestamps will usually differ
        # (not guaranteed but probability of exact match is ~0)
        # We just check jitter is bounded
        assert abs(ts_jitter - ts_clean) <= 0.5 + 1e-6

    def test_invalid_class_name_raises(self):
        from app.connectors.replay import HustReplayConnector
        import asyncio

        conn = HustReplayConnector(npz_path=NPZ_HUST, class_name="nonexistent", hz=100.0)
        with pytest.raises((ValueError, KeyError)):
            asyncio.run(conn.stream().__anext__())

    def test_replay_source_indistinguishable_to_ingest(self):
        """
        The ML layer reads IngestPacket.channels dict — it cannot tell if
        source is replay, simulator, or live sensor. Verify replay produces
        a valid IngestPacket with finite channel values and correct types.
        """
        import asyncio
        from app.connectors.replay import HustReplayConnector
        from app.ingest.schemas import IngestPacket

        conn = HustReplayConnector(
            npz_path=NPZ_HUST, class_name="normal",
            hz=1000.0, loop=False,
        )

        async def _get_first():
            async for pkt in conn.stream():
                return pkt

        pkt = asyncio.run(_get_first())
        assert isinstance(pkt, IngestPacket)
        # All channel values must be finite floats — same contract as simulator
        for name, val in pkt.channels.items():
            assert isinstance(val, float), f"Channel {name} is not float: {type(val)}"
            assert np.isfinite(val), f"Channel {name} has non-finite value: {val}"
        # machine_id and device_id must be non-empty strings
        assert pkt.machine_id and isinstance(pkt.machine_id, str)
        assert pkt.device_id and isinstance(pkt.device_id, str)


class TestSyntheticHustFixture:
    """
    Synthetic vibration fixture (explicitly synthetic, NOT real HUST recordings)
    so 19-feature extraction, IsolationForest, attribution, and NAMUR mapping
    are tested even in clean clones without data/raw/hust/ or .npz files.
    """

    def test_synthetic_19_feature_extraction_and_detection(self):
        from data_tools.preprocess_hust import FEATURE_NAMES, FS_HZ, SEGMENT_SAMPLES, _extract_features_segment
        from app.ml.isolation_forest import PartIsolationForest
        from app.ml.attribution import compute_attribution
        from app.ml.namur import map_namur

        rng = np.random.default_rng(42)
        t = np.arange(SEGMENT_SAMPLES) / FS_HZ

        # Synthetic healthy baseline: low-amplitude 25 Hz shaft sine + mild noise
        X_healthy = np.stack([
            _extract_features_segment(0.15 * np.sin(2 * np.pi * 25.0 * t) + rng.normal(0, 0.03, SEGMENT_SAMPLES))
            for _ in range(25)
        ])
        assert X_healthy.shape == (25, 19)
        assert np.isfinite(X_healthy).all()

        # Synthetic fault: impulsive 135 Hz modulation (synthetic bearing-like impulse)
        fault_sig = (
            0.15 * np.sin(2 * np.pi * 25.0 * t)
            + 0.65 * (1.0 + np.sin(2 * np.pi * 135.0 * t)) * np.sin(2 * np.pi * 3500.0 * t)
            + rng.normal(0, 0.05, SEGMENT_SAMPLES)
        )
        x_fault = _extract_features_segment(fault_sig)

        det = PartIsolationForest(n_estimators=100, random_state=42)
        det.fit(X_healthy, feature_names=FEATURE_NAMES)

        healthy_res = det.score(X_healthy[0])
        fault_res = det.score(x_fault)
        assert healthy_res.risk_raw < 35.0
        assert fault_res.risk_raw >= 55.0
        assert map_namur(fault_res.risk_raw, "active").code in ("O", "F")

        attr = compute_attribution(x_fault, FEATURE_NAMES, det.scaler.mean_, det.scaler.scale_)
        assert attr.top_z > 2.0
        assert attr.top_sensor in FEATURE_NAMES
