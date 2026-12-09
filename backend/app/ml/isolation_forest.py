"""
app/ml/isolation_forest.py — Per-part Isolation Forest trained on healthy data only.

Produces:
  - raw decision score (higher = more normal; negative = outlier)
  - 0–100 risk index (a heuristic severity index, NOT a calibrated probability)
  - binary anomaly flag
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.ensemble._iforest import _average_path_length
from sklearn.preprocessing import StandardScaler


@dataclass(frozen=True)
class AnomalyScore:
    """Output of scoring a single feature vector."""

    risk_raw: float
    decision_score: float
    is_anomaly: bool


class PartIsolationForest:
    """
    Unsupervised per-part anomaly detector.

    Trained exclusively on healthy baseline windows; never requires failure labels.
    Risk calibration:
      - Using the healthy training distribution of `-decision_function(X)`:
        - median healthy score -> ~10 risk
        - 95th percentile healthy score -> ~35 risk (NAMUR N->M boundary)
        - threshold (decision_function == 0) -> ~60 risk (NAMUR O)
        - severe outliers -> asymptotically approach 100 via logistic curve.
    """

    def __init__(
        self,
        n_estimators: int = 150,
        contamination: float = 0.02,
        random_state: int = 42,
    ) -> None:
        self.n_estimators = n_estimators
        self.contamination = contamination
        self.random_state = random_state

        self.scaler = StandardScaler()
        self.model = IsolationForest(
            n_estimators=n_estimators,
            contamination=contamination,
            random_state=random_state,
            n_jobs=1,
        )
        self._fitted = False
        self._healthy_median: float = 0.0
        self._healthy_iqr: float = 0.1
        self.feature_names: list[str] = []
        self._fast_trees: list = []
        self._fast_leaf_depths: list[np.ndarray] = []
        self._fast_feats: list[np.ndarray] = []
        self._fast_all_feats: bool = True
        self._fast_denom: float = 1.0
        self._fast_offset: float = 0.0

    @property
    def fitted(self) -> bool:
        return self._fitted

    def fit(self, X_healthy: np.ndarray, feature_names: list[str] | None = None) -> None:
        """Fit scaler and Isolation Forest on healthy baseline feature matrix (N, D)."""
        if X_healthy.ndim != 2 or X_healthy.shape[0] < 5:
            raise ValueError(f"Need at least 5 healthy samples, got shape {X_healthy.shape}")

        X_clean = np.nan_to_num(X_healthy.astype(np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        X_scaled = self.scaler.fit_transform(X_clean)
        # Guard against zero-variance features in flat healthy channels
        self.scaler.scale_ = np.where(self.scaler.scale_ < 1e-6, 1.0, self.scaler.scale_)
        X_scaled = (X_clean - self.scaler.mean_) / self.scaler.scale_

        self.model.fit(X_scaled)
        train_anom = -self.model.decision_function(X_scaled)
        self._healthy_median = float(np.median(train_anom))
        q75, q25 = np.percentile(train_anom, [75, 25])
        self._healthy_iqr = float(max(q75 - q25, 0.02))
        self.feature_names = list(feature_names) if feature_names else []
        self._init_fast_scorer(X_scaled.shape[1])
        self._fitted = True

    def _init_fast_scorer(self, n_features: int) -> None:
        """Precompute per-tree leaf depths to avoid joblib/Parallel overhead at inference."""
        m = self.model
        if not (hasattr(m, "_decision_path_lengths") and hasattr(m, "_average_path_length_per_tree")):
            self._fast_trees = []
            return
        self._fast_trees = [est.tree_ for est in m.estimators_]
        self._fast_leaf_depths = [
            m._decision_path_lengths[i] + m._average_path_length_per_tree[i] - 1.0
            for i in range(len(m.estimators_))
        ]
        self._fast_feats = list(m.estimators_features_)
        self._fast_all_feats = all(
            len(f) == n_features and np.array_equal(f, np.arange(n_features))
            for f in self._fast_feats
        )
        self._fast_denom = float(len(m.estimators_) * _average_path_length([m._max_samples])[0])
        self._fast_offset = float(m.offset_)
        self._init_packed_trees()

    def _init_packed_trees(self) -> None:
        """
        Pack every tree into padded (n_trees, max_nodes) arrays so one sample can be
        routed through all trees at once with a handful of numpy ops per depth level,
        instead of one Python-level tree.apply() call per tree (~1 ms per part per packet).
        """
        trees = self._fast_trees
        if not trees:
            self._packed = None
            return
        n_trees = len(trees)
        max_nodes = max(t.node_count for t in trees)
        left = np.full((n_trees, max_nodes), -1, dtype=np.int64)
        right = np.full((n_trees, max_nodes), -1, dtype=np.int64)
        feat = np.zeros((n_trees, max_nodes), dtype=np.int64)
        thr = np.zeros((n_trees, max_nodes), dtype=np.float64)
        depth = np.zeros((n_trees, max_nodes), dtype=np.float64)
        for i, (tr, ld, f) in enumerate(zip(trees, self._fast_leaf_depths, self._fast_feats)):
            n = tr.node_count
            left[i, :n] = tr.children_left
            right[i, :n] = tr.children_right
            local = np.where(tr.feature >= 0, tr.feature, 0)
            feat[i, :n] = np.asarray(f)[local]  # map per-tree feature subset to global column
            thr[i, :n] = tr.threshold
            depth[i, :n] = ld
        self._packed = (left, right, feat, thr, depth, int(max(t.max_depth for t in trees)))

    def _decision_function_fast(self, X_scaled: np.ndarray) -> np.ndarray:
        """Exact equivalent of IsolationForest.decision_function without joblib dispatch overhead."""
        if not self._fast_trees:
            return self.model.decision_function(X_scaled)
        X32 = np.ascontiguousarray(X_scaled, dtype=np.float32)
        packed = getattr(self, "_packed", None)
        if X32.shape[0] == 1 and packed is not None:
            left, right, feat, thr, leaf_depth, max_depth = packed
            x = X32[0].astype(np.float64)  # sklearn compares float32 inputs against float64 thresholds
            rows = np.arange(left.shape[0])
            node = np.zeros(left.shape[0], dtype=np.int64)
            for _ in range(max_depth):
                is_split = left[rows, node] != -1
                if not is_split.any():
                    break
                go_left = x[feat[rows, node]] <= thr[rows, node]
                nxt = np.where(go_left, left[rows, node], right[rows, node])
                node = np.where(is_split, nxt, node)
            depths = float(leaf_depth[rows, node].sum())
            score = -(2.0 ** (-depths / self._fast_denom)) if self._fast_denom != 0 else -1.0
            return np.array([score - self._fast_offset], dtype=np.float64)
        if X32.shape[0] == 1:
            if self._fast_all_feats:
                depths = sum(float(ld[tr.apply(X32)[0]]) for tr, ld in zip(self._fast_trees, self._fast_leaf_depths))
            else:
                depths = sum(
                    float(ld[tr.apply(X32[:, f])[0]])
                    for tr, ld, f in zip(self._fast_trees, self._fast_leaf_depths, self._fast_feats)
                )
            score = -(2.0 ** (-depths / self._fast_denom)) if self._fast_denom != 0 else -1.0
            return np.array([score - self._fast_offset], dtype=np.float64)

        depths_arr = np.zeros(X32.shape[0], dtype=np.float64)
        if self._fast_all_feats:
            for tr, ld in zip(self._fast_trees, self._fast_leaf_depths):
                depths_arr += ld[tr.apply(X32)]
        else:
            for tr, ld, f in zip(self._fast_trees, self._fast_leaf_depths, self._fast_feats):
                depths_arr += ld[tr.apply(X32[:, f])]
        scores = -(2.0 ** (-depths_arr / self._fast_denom)) if self._fast_denom != 0 else np.full(X32.shape[0], -1.0)
        return scores - self._fast_offset

    def _calibrate_risk(self, anom_score: float, x_scaled: np.ndarray | None = None) -> float:
        """
        Map raw anomaly score (-decision_function) and scaled feature magnitude to [0, 100].

        Combines Isolation Forest path-length deviation (z_if) with bounded RMS Z-score
        so that small-N warmup baselines (e.g., 20-50 packets) still detect strong
        single-sensor shifts reliably.
        """
        z_if = (anom_score - self._healthy_median) / max(self._healthy_iqr, 0.05)
        z_eff = z_if
        rms_z = (
            float(np.sqrt(np.mean(np.minimum(np.abs(x_scaled), 8.0) ** 2)))
            if x_scaled is not None
            else 0.0
        )
        if rms_z > 2.8:
            z_eff = max(z_if, (rms_z - 1.5) * 1.6)
        elif anom_score < 0.0:
            # Isolation Forest classifies sample as inlier (decision_function > 0) and
            # scaled features are within normal bounds -> keep within NAMUR Normal (<35)
            z_eff = min(z_if, 2.0)
        risk = 100.0 / (1.0 + np.exp(-0.85 * (z_eff - 3.5)))
        return float(np.clip(risk, 0.0, 100.0))

    def _validate_input_array(self, arr: np.ndarray, *, batch: bool) -> np.ndarray:
        """Validate input shape, feature dimension, and finiteness before scoring."""
        try:
            x = np.asarray(arr, dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid numeric feature input: {exc}") from exc

        expected_dim = int(self.scaler.mean_.shape[0])
        if batch:
            if x.ndim != 2 or x.shape[0] < 1 or x.shape[1] != expected_dim:
                raise ValueError(
                    f"Expected 2D batch of shape (N, {expected_dim}) with N >= 1, got {x.shape}"
                )
        else:
            if x.ndim == 1:
                if x.shape[0] != expected_dim:
                    raise ValueError(
                        f"Expected 1D feature vector of length {expected_dim}, got {x.shape}"
                    )
                x = x.reshape(1, expected_dim)
            elif x.ndim == 2 and x.shape == (1, expected_dim):
                pass
            else:
                raise ValueError(
                    f"Expected 1D vector of length {expected_dim} or shape (1, {expected_dim}), got {x.shape}"
                )

        if not np.isfinite(x).all():
            n_nan = int(np.isnan(x).sum())
            n_posinf = int(np.isposinf(x).sum())
            n_neginf = int(np.isneginf(x).sum())
            raise ValueError(
                f"Invalid non-finite values in feature input (nan={n_nan}, +inf={n_posinf}, -inf={n_neginf})"
            )
        return x

    def score(self, x: np.ndarray) -> AnomalyScore:
        """Score a single 1D feature vector."""
        if not self._fitted:
            raise RuntimeError("PartIsolationForest must be fitted before scoring")

        x_2d = self._validate_input_array(x, batch=False)
        x_scaled = (x_2d - self.scaler.mean_) / self.scaler.scale_
        dec = float(self._decision_function_fast(x_scaled)[0])
        pred = -1 if dec < 0.0 else 1
        risk = self._calibrate_risk(-dec, x_scaled=x_scaled[0])
        return AnomalyScore(
            risk_raw=round(risk, 2),
            decision_score=round(dec, 5),
            is_anomaly=(pred == -1 or risk >= 60.0),
        )

    def score_batch(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Batch-score (N, D) matrix -> (risk_raw_arr, anomaly_score_arr)."""
        if not self._fitted:
            raise RuntimeError("PartIsolationForest must be fitted before scoring")
        X_clean = self._validate_input_array(X, batch=True)
        X_scaled = (X_clean - self.scaler.mean_) / self.scaler.scale_
        anom_scores = -self._decision_function_fast(X_scaled)
        risks = np.array(
            [self._calibrate_risk(float(s), x_scaled=X_scaled[i]) for i, s in enumerate(anom_scores)],
            dtype=np.float32,
        )
        return risks, anom_scores
