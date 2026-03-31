from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Mapping

import numpy as np

from ml.models.bayesian import BayesianRecoveryModel, LEVELS


@dataclass(slots=True)
class SimulationInput:
    calendar_load: str | None = None
    email_load: str | None = None
    workout_load: str | None = None


@dataclass(slots=True)
class SimulationDayResult:
    day_index: int
    expected_sleep_score: float
    expected_recovery_score: float
    high_recovery_probability: float
    dominant_recovery_state: str
    objective_score: float


@dataclass(slots=True)
class OptimizationTarget:
    high_recovery_weight: float = 1.0
    sleep_weight: float = 0.30
    load_penalty_weight: float = 0.20


@dataclass(slots=True)
class OptimizedPlan:
    target: OptimizationTarget
    inputs: list[SimulationInput]
    day_results: list[SimulationDayResult]

    @property
    def objective_total(self) -> float:
        return float(sum(item.objective_score for item in self.day_results))


class MonteCarloSimulator:
    def __init__(self, model: BayesianRecoveryModel, *, seed: int = 42) -> None:
        self.model = model
        self.rng = np.random.default_rng(seed)

    def simulate_horizon(
        self,
        plans: list[SimulationInput],
        *,
        iterations: int = 1000,
        initial_prev_recovery: str = "medium",
        target: OptimizationTarget | None = None,
    ) -> list[SimulationDayResult]:
        iterations = max(10, int(iterations))
        target = target or OptimizationTarget()
        prev_states = [
            initial_prev_recovery if initial_prev_recovery in LEVELS else "medium"
        ] * iterations

        outputs: list[SimulationDayResult] = []
        for day_idx, plan in enumerate(plans, start=1):
            recovery_scores: list[float] = []
            sleep_scores: list[float] = []
            high_hits = 0
            next_prev_states: list[str] = []

            for iter_idx in range(iterations):
                calendar_load = self._resolve_root_state(
                    feature_name="calendar_load",
                    explicit_value=plan.calendar_load,
                )
                email_load = self._resolve_root_state(
                    feature_name="email_load",
                    explicit_value=plan.email_load,
                )
                workout_load = self._resolve_root_state(
                    feature_name="workout_load",
                    explicit_value=plan.workout_load,
                )
                prev_recovery = prev_states[iter_idx]

                sleep_dist = self.model.predict_sleep_distribution(
                    {
                        "calendar_load": calendar_load,
                        "email_load": email_load,
                    }
                )
                sleep_state = self._sample_state(sleep_dist)

                recovery_dist = self.model.predict_recovery_distribution(
                    {
                        "sleep_state": sleep_state,
                        "workout_load": workout_load,
                        "prev_recovery": prev_recovery,
                    }
                )
                recovery_state = self._sample_state(recovery_dist)

                sleep_score = self.model.expected_sleep_score(
                    {sleep_state: 1.0},
                )
                recovery_score = self.model.expected_recovery_score(
                    {recovery_state: 1.0},
                )

                sleep_scores.append(sleep_score)
                recovery_scores.append(recovery_score)
                if recovery_state == "high":
                    high_hits += 1
                next_prev_states.append(recovery_state)

            prev_states = next_prev_states
            expected_sleep = float(np.mean(sleep_scores)) if sleep_scores else 0.0
            expected_recovery = (
                float(np.mean(recovery_scores)) if recovery_scores else 0.0
            )
            high_probability = float(high_hits / iterations)
            dominant_state = self.model.bin_numeric("recovery_score", expected_recovery)
            objective = self._objective(
                plan=plan,
                expected_sleep=expected_sleep,
                high_recovery_probability=high_probability,
                target=target,
            )
            outputs.append(
                SimulationDayResult(
                    day_index=day_idx,
                    expected_sleep_score=expected_sleep,
                    expected_recovery_score=expected_recovery,
                    high_recovery_probability=high_probability,
                    dominant_recovery_state=dominant_state,
                    objective_score=objective,
                )
            )

        return outputs

    def optimize_route(
        self,
        *,
        horizon_days: int,
        fixed_inputs: Mapping[int, SimulationInput] | None = None,
        iterations: int = 700,
        initial_prev_recovery: str = "medium",
        target: OptimizationTarget | None = None,
    ) -> OptimizedPlan:
        target = target or OptimizationTarget()
        fixed_inputs = fixed_inputs or {}

        plans: list[SimulationInput] = []
        day_results: list[SimulationDayResult] = []
        current_prev = (
            initial_prev_recovery if initial_prev_recovery in LEVELS else "medium"
        )

        for day_idx in range(1, horizon_days + 1):
            if day_idx in fixed_inputs:
                candidates = [fixed_inputs[day_idx]]
            else:
                candidates = [
                    SimulationInput(
                        calendar_load=calendar_load,
                        email_load=email_load,
                        workout_load=workout_load,
                    )
                    for calendar_load, email_load, workout_load in product(
                        LEVELS,
                        LEVELS,
                        LEVELS,
                    )
                ]

            best_candidate = candidates[0]
            best_result = self.simulate_horizon(
                [best_candidate],
                iterations=iterations,
                initial_prev_recovery=current_prev,
                target=target,
            )[0]

            for candidate in candidates[1:]:
                result = self.simulate_horizon(
                    [candidate],
                    iterations=iterations,
                    initial_prev_recovery=current_prev,
                    target=target,
                )[0]
                if result.objective_score > best_result.objective_score:
                    best_candidate = candidate
                    best_result = result

            plans.append(best_candidate)
            day_results.append(
                SimulationDayResult(
                    day_index=day_idx,
                    expected_sleep_score=best_result.expected_sleep_score,
                    expected_recovery_score=best_result.expected_recovery_score,
                    high_recovery_probability=best_result.high_recovery_probability,
                    dominant_recovery_state=best_result.dominant_recovery_state,
                    objective_score=best_result.objective_score,
                )
            )
            current_prev = best_result.dominant_recovery_state

        return OptimizedPlan(target=target, inputs=plans, day_results=day_results)

    def _resolve_root_state(
        self,
        *,
        feature_name: str,
        explicit_value: str | None,
    ) -> str:
        if explicit_value in LEVELS:
            return explicit_value
        priors = self.model.root_priors.get(feature_name, {})
        if not priors:
            return "medium"
        return self._sample_state(priors)

    def _sample_state(self, distribution: Mapping[str, float]) -> str:
        probs = np.array([float(distribution.get(level, 0.0)) for level in LEVELS])
        if probs.sum() <= 0:
            probs = np.array([1.0 / len(LEVELS)] * len(LEVELS))
        else:
            probs = probs / probs.sum()
        idx = int(self.rng.choice(len(LEVELS), p=probs))
        return LEVELS[idx]

    def _objective(
        self,
        *,
        plan: SimulationInput,
        expected_sleep: float,
        high_recovery_probability: float,
        target: OptimizationTarget,
    ) -> float:
        load_penalty = _load_penalty(plan)
        return float(
            target.high_recovery_weight * high_recovery_probability
            + target.sleep_weight * (expected_sleep / 100.0)
            - target.load_penalty_weight * load_penalty
        )


def _load_penalty(plan: SimulationInput) -> float:
    penalty_map = {"low": 0.0, "medium": 0.5, "high": 1.0}
    values = [plan.calendar_load, plan.email_load, plan.workout_load]
    penalties = [penalty_map.get(value, 0.5) for value in values]
    return float(sum(penalties) / len(penalties))
