from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

LEVELS = ("low", "medium", "high")


@dataclass(slots=True)
class BayesianFitStats:
    rows: int
    train_start: str
    train_end: str


class BayesianRecoveryModel:
    def __init__(self, *, smoothing: float = 1.0) -> None:
        self.smoothing = max(float(smoothing), 1e-6)
        self.bin_edges: dict[str, tuple[float, float]] = {}
        self.root_priors: dict[str, dict[str, float]] = {}
        self.sleep_cpt: dict[tuple[str, str], dict[str, float]] = {}
        self.recovery_cpt: dict[tuple[str, str, str], dict[str, float]] = {}
        self.sleep_prior: dict[str, float] = {
            level: 1.0 / len(LEVELS) for level in LEVELS
        }
        self.recovery_prior: dict[str, float] = {
            level: 1.0 / len(LEVELS) for level in LEVELS
        }
        self._is_fitted = False

    def fit(self, frame: pd.DataFrame) -> BayesianFitStats:
        model_frame = self._make_model_frame(frame, fit_edges=True)
        if model_frame.empty:
            raise RuntimeError("No rows available for Bayesian model training")

        self.root_priors = {
            "calendar_load": _distribution(
                model_frame["calendar_load"], self.smoothing
            ),
            "email_load": _distribution(model_frame["email_load"], self.smoothing),
            "workout_load": _distribution(model_frame["workout_load"], self.smoothing),
            "prev_recovery": _distribution(
                model_frame["prev_recovery"], self.smoothing
            ),
        }
        self.sleep_prior = _distribution(model_frame["sleep_state"], self.smoothing)
        self.recovery_prior = _distribution(
            model_frame["recovery_state"], self.smoothing
        )

        self.sleep_cpt = {}
        grouped_sleep = model_frame.groupby(["calendar_load", "email_load"])
        for (calendar_load, email_load), subset in grouped_sleep:
            self.sleep_cpt[(calendar_load, email_load)] = _distribution(
                subset["sleep_state"],
                self.smoothing,
            )

        self.recovery_cpt = {}
        grouped_recovery = model_frame.groupby(
            ["sleep_state", "workout_load", "prev_recovery"]
        )
        for (sleep_state, workout_load, prev_recovery), subset in grouped_recovery:
            self.recovery_cpt[(sleep_state, workout_load, prev_recovery)] = (
                _distribution(
                    subset["recovery_state"],
                    self.smoothing,
                )
            )

        self._is_fitted = True
        return BayesianFitStats(
            rows=len(model_frame),
            train_start=str(model_frame["date"].min()),
            train_end=str(model_frame["date"].max()),
        )

    def predict_sleep_distribution(
        self,
        evidence: Mapping[str, str],
    ) -> dict[str, float]:
        self._ensure_fitted()
        calendar_dist = self._root_distribution("calendar_load", evidence)
        email_dist = self._root_distribution("email_load", evidence)

        out = {level: 0.0 for level in LEVELS}
        for calendar_state, calendar_prob in calendar_dist.items():
            for email_state, email_prob in email_dist.items():
                cpt = self.sleep_cpt.get(
                    (calendar_state, email_state), self.sleep_prior
                )
                for level in LEVELS:
                    out[level] += calendar_prob * email_prob * cpt.get(level, 0.0)
        return _normalize_distribution(out)

    def predict_recovery_distribution(
        self,
        evidence: Mapping[str, str],
    ) -> dict[str, float]:
        self._ensure_fitted()

        if "sleep_state" in evidence and evidence["sleep_state"] in LEVELS:
            sleep_dist = {level: 0.0 for level in LEVELS}
            sleep_dist[evidence["sleep_state"]] = 1.0
        else:
            sleep_dist = self.predict_sleep_distribution(evidence)

        workout_dist = self._root_distribution("workout_load", evidence)
        prev_dist = self._root_distribution("prev_recovery", evidence)

        out = {level: 0.0 for level in LEVELS}
        for sleep_state, sleep_prob in sleep_dist.items():
            for workout_state, workout_prob in workout_dist.items():
                for prev_state, prev_prob in prev_dist.items():
                    cpt = self.recovery_cpt.get(
                        (sleep_state, workout_state, prev_state),
                        self.recovery_prior,
                    )
                    for level in LEVELS:
                        out[level] += (
                            sleep_prob * workout_prob * prev_prob * cpt.get(level, 0.0)
                        )
        return _normalize_distribution(out)

    def expected_sleep_score(self, distribution: Mapping[str, float]) -> float:
        return self._expected_score(distribution, variable="sleep_score")

    def expected_recovery_score(self, distribution: Mapping[str, float]) -> float:
        return self._expected_score(distribution, variable="recovery_score")

    def dominant_state(self, distribution: Mapping[str, float]) -> str:
        if not distribution:
            return "medium"
        return max(distribution.items(), key=lambda item: item[1])[0]

    def bin_numeric(self, variable: str, value: float | int | None) -> str:
        if value is None:
            return "medium"
        edges = self.bin_edges.get(variable)
        numeric = float(value)
        if edges is None:
            return "medium"
        low_edge, high_edge = edges
        if numeric <= low_edge:
            return "low"
        if numeric <= high_edge:
            return "medium"
        return "high"

    def input_evidence_from_row(self, row: Mapping[str, object]) -> dict[str, str]:
        calendar_proxy = _safe_float(row.get("calendar_minutes"), 0.0) + (
            45.0 * _safe_float(row.get("calendar_late_meetings"), 0.0)
        )
        email_proxy = (
            2.0 * _safe_float(row.get("email_critical_count"), 0.0)
            + _safe_float(row.get("email_after_hours_count"), 0.0)
            + _safe_float(row.get("email_incoming_count"), 0.0) / 8.0
        )
        workout_proxy = _safe_float(row.get("workout_strain"), 0.0)

        return {
            "calendar_load": self.bin_numeric("calendar_proxy", calendar_proxy),
            "email_load": self.bin_numeric("email_proxy", email_proxy),
            "workout_load": self.bin_numeric("workout_proxy", workout_proxy),
        }

    def to_artifact(self) -> dict[str, object]:
        self._ensure_fitted()

        def encode_key(parts: tuple[str, ...]) -> str:
            return "|".join(parts)

        return {
            "smoothing": self.smoothing,
            "bin_edges": {k: [v[0], v[1]] for k, v in self.bin_edges.items()},
            "root_priors": self.root_priors,
            "sleep_prior": self.sleep_prior,
            "recovery_prior": self.recovery_prior,
            "sleep_cpt": {encode_key(k): v for k, v in self.sleep_cpt.items()},
            "recovery_cpt": {encode_key(k): v for k, v in self.recovery_cpt.items()},
        }

    @classmethod
    def from_artifact(cls, artifact: Mapping[str, object]) -> BayesianRecoveryModel:
        model = cls(smoothing=float(artifact.get("smoothing", 1.0)))
        model.bin_edges = {
            str(k): (float(v[0]), float(v[1]))
            for k, v in dict(artifact.get("bin_edges", {})).items()
        }
        model.root_priors = {
            str(k): {str(s): float(p) for s, p in dict(v).items()}
            for k, v in dict(artifact.get("root_priors", {})).items()
        }
        model.sleep_prior = {
            str(k): float(v) for k, v in dict(artifact.get("sleep_prior", {})).items()
        }
        model.recovery_prior = {
            str(k): float(v)
            for k, v in dict(artifact.get("recovery_prior", {})).items()
        }
        model.sleep_cpt = {
            tuple(key.split("|")): {str(s): float(p) for s, p in dict(value).items()}
            for key, value in dict(artifact.get("sleep_cpt", {})).items()
        }
        model.recovery_cpt = {
            tuple(key.split("|")): {str(s): float(p) for s, p in dict(value).items()}
            for key, value in dict(artifact.get("recovery_cpt", {})).items()
        }
        model._is_fitted = True
        return model

    def _make_model_frame(
        self, frame: pd.DataFrame, *, fit_edges: bool
    ) -> pd.DataFrame:
        required = {
            "date",
            "calendar_minutes",
            "calendar_late_meetings",
            "email_critical_count",
            "email_after_hours_count",
            "email_incoming_count",
            "workout_strain",
            "sleep_performance",
            "recovery_score",
        }
        missing = required - set(frame.columns)
        if missing:
            missing_cols = ", ".join(sorted(missing))
            raise RuntimeError(f"Missing required dataset columns: {missing_cols}")

        work = frame.copy()
        work = work.sort_values("date").reset_index(drop=True)

        work["calendar_proxy"] = pd.to_numeric(
            work["calendar_minutes"], errors="coerce"
        ).fillna(0.0) + 45.0 * pd.to_numeric(
            work["calendar_late_meetings"], errors="coerce"
        ).fillna(0.0)
        work["email_proxy"] = (
            2.0
            * pd.to_numeric(work["email_critical_count"], errors="coerce").fillna(0.0)
            + pd.to_numeric(work["email_after_hours_count"], errors="coerce").fillna(
                0.0
            )
            + pd.to_numeric(work["email_incoming_count"], errors="coerce").fillna(0.0)
            / 8.0
        )
        work["workout_proxy"] = pd.to_numeric(
            work["workout_strain"], errors="coerce"
        ).fillna(0.0)
        work["sleep_score"] = pd.to_numeric(work["sleep_performance"], errors="coerce")
        work["recovery_score"] = pd.to_numeric(work["recovery_score"], errors="coerce")

        if fit_edges:
            self.bin_edges = {
                "calendar_proxy": _quantile_edges(work["calendar_proxy"]),
                "email_proxy": _quantile_edges(work["email_proxy"]),
                "workout_proxy": _quantile_edges(work["workout_proxy"]),
                "sleep_score": _quantile_edges(work["sleep_score"]),
                "recovery_score": _quantile_edges(work["recovery_score"]),
            }
        if not self.bin_edges:
            raise RuntimeError("Model bin edges are not initialized")

        work["calendar_load"] = work["calendar_proxy"].map(
            lambda value: self.bin_numeric("calendar_proxy", value)
        )
        work["email_load"] = work["email_proxy"].map(
            lambda value: self.bin_numeric("email_proxy", value)
        )
        work["workout_load"] = work["workout_proxy"].map(
            lambda value: self.bin_numeric("workout_proxy", value)
        )
        work["sleep_state"] = work["sleep_score"].map(
            lambda value: self.bin_numeric("sleep_score", value)
        )
        work["recovery_state"] = work["recovery_score"].map(
            lambda value: self.bin_numeric("recovery_score", value)
        )
        work["prev_recovery"] = work["recovery_state"].shift(1)
        work["prev_recovery"] = work["prev_recovery"].fillna(work["recovery_state"])

        return work.dropna(subset=["sleep_score", "recovery_score"]).copy()

    def _root_distribution(
        self,
        feature_name: str,
        evidence: Mapping[str, str],
    ) -> dict[str, float]:
        value = evidence.get(feature_name)
        if value in LEVELS:
            out = {level: 0.0 for level in LEVELS}
            out[value] = 1.0
            return out
        prior = self.root_priors.get(feature_name)
        if prior:
            return prior
        uniform = 1.0 / len(LEVELS)
        return {level: uniform for level in LEVELS}

    def _expected_score(
        self, distribution: Mapping[str, float], *, variable: str
    ) -> float:
        edges = self.bin_edges.get(variable)
        if edges is None:
            centers = {"low": 33.0, "medium": 66.0, "high": 85.0}
        else:
            low_edge, high_edge = edges
            centers = {
                "low": max(low_edge * 0.5, 0.0),
                "medium": (low_edge + high_edge) / 2.0,
                "high": min((high_edge + 100.0) / 2.0, 100.0),
            }
        return float(
            sum(
                centers[level] * float(distribution.get(level, 0.0)) for level in LEVELS
            )
        )

    def _ensure_fitted(self) -> None:
        if not self._is_fitted:
            raise RuntimeError("BayesianRecoveryModel is not fitted")


def _distribution(values: pd.Series, smoothing: float) -> dict[str, float]:
    counts = {level: float(smoothing) for level in LEVELS}
    for value in values:
        if value in LEVELS:
            counts[value] += 1.0
    return _normalize_distribution(counts)


def _normalize_distribution(values: Mapping[str, float]) -> dict[str, float]:
    total = float(sum(values.values()))
    if total <= 0:
        uniform = 1.0 / len(LEVELS)
        return {level: uniform for level in LEVELS}
    return {level: float(values.get(level, 0.0)) / total for level in LEVELS}


def _quantile_edges(series: pd.Series) -> tuple[float, float]:
    clean = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=float)
    if clean.size == 0:
        return 0.0, 1.0
    q1, q2 = np.quantile(clean, [1.0 / 3.0, 2.0 / 3.0])
    if not np.isfinite(q1):
        q1 = float(np.nanmedian(clean))
    if not np.isfinite(q2):
        q2 = float(np.nanmedian(clean))
    if q2 <= q1:
        q2 = q1 + 1e-6
    return float(q1), float(q2)


def _safe_float(value: object, default: float) -> float:
    if value is None:
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if np.isnan(out):
        return default
    return out
