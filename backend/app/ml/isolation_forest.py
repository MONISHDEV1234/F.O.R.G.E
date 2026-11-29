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
        self._fitted = True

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

    def score(self, x: np.ndarray) -> AnomalyScore:
        """Score a single 1D feature vector."""
        if not self._fitted:
            raise RuntimeError("PartIsolationForest must be fitted before scoring")

        x_2d = np.nan_to_num(x.reshape(1, -1).astype(np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        x_scaled = (x_2d - self.scaler.mean_) / self.scaler.scale_
        dec = float(self.model.decision_function(x_scaled)[0])
        pred = int(self.model.predict(x_scaled)[0])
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
        X_clean = np.nan_to_num(X.astype(np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        X_scaled = (X_clean - self.scaler.mean_) / self.scaler.scale_
        anom_scores = -self.model.decision_function(X_scaled)
        risks = np.array([self._calibrate_risk(float(s)) for s in anom_scores], dtype=np.float32)
        return risks, anom_scores
