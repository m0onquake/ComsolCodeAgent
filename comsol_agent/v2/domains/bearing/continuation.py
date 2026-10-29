"""Direction-aware, bounded radial-load continuation planning."""

from __future__ import annotations

import math
from enum import StrEnum

from pydantic import Field

from comsol_agent.v2.contracts.models import ContractModel

from .models import BearingSpec, LoadDirection


class ContinuationChunk(ContractModel):
    values_n: tuple[float, ...] = Field(min_length=1)
    reuse_previous_solution: bool = True


class ContinuationProfile(StrEnum):
    ENGINEERING_PREVIEW = "engineering_preview"
    STRICT_VERIFIED = "strict_verified"


class ContinuationPlan(ContractModel):
    parameter: str = "radial_load"
    target_n: float
    direction: LoadDirection
    chunks: tuple[ContinuationChunk, ...]
    max_solves: int = Field(ge=1)
    profile: ContinuationProfile = ContinuationProfile.STRICT_VERIFIED
    effective_solver_relative_tolerance: float = Field(gt=0, le=0.1)
    rollback_checkpoint: str = "B_configured_model"
    success_criteria: tuple[str, ...] = (
        "target_load_reached",
        "solve_converged",
        "strict_physics_audit_passed",
    )

    @property
    def load_points_n(self) -> tuple[float, ...]:
        return tuple(value for chunk in self.chunks for value in chunk.values_n)


def build_continuation(
    spec: BearingSpec,
    *,
    last_converged_n: float | None = None,
    profile: ContinuationProfile | str = ContinuationProfile.STRICT_VERIFIED,
    refinement: int = 0,
    adaptive_start_n: float | None = None,
    failure_interval_upper_n: float | None = None,
    failure_interval_substeps: int = 4,
) -> ContinuationPlan:
    profile = ContinuationProfile(profile)
    target = spec.target_radial_load_n
    directional = spec.load_direction != LoadDirection.POSITIVE_X
    if profile == ContinuationProfile.ENGINEERING_PREVIEW:
        fractions = (
            (
                0.005,
                0.01,
                0.015,
                0.02,
                0.025,
                0.03,
                0.035,
                0.04,
                0.045,
                0.05,
                0.055,
                0.06,
                0.065,
                0.07,
                0.075,
                0.08,
                0.085,
                0.09,
                0.095,
                0.1,
                0.125,
                0.15,
                0.25,
                0.35,
                0.5,
                0.75,
                1.0,
            )
            if refinement >= 2
            else (
                0.005,
                0.01,
                0.02,
                0.03,
                0.04,
                0.05,
                0.0625,
                0.075,
                0.0875,
                0.1,
                0.25,
                0.5,
                0.75,
                1.0,
            )
            if refinement == 1
            else (0.01, 0.1, 1.0)
        )
    else:
        fractions = (
            (0.001, 0.005, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0)
            if directional
            else (0.001, 0.01, 0.05, 0.1, 0.5, 1.0)
        )
    values = [min(1.0e-4, target * 0.001)]
    if adaptive_start_n is not None:
        if not math.isfinite(adaptive_start_n) or adaptive_start_n <= 0:
            raise ValueError("adaptive_start_n must be finite and positive")
        adaptive_start_n = min(target, adaptive_start_n)
        values = [adaptive_start_n]
    values.extend(target * fraction for fraction in fractions)
    values = [
        value for value in values if value <= target * (1 + 1e-12) and value > 0
    ]
    if adaptive_start_n is not None:
        values = [value for value in values if value >= adaptive_start_n]
    values.append(target)
    if failure_interval_upper_n is not None:
        if (
            last_converged_n is None
            or not math.isfinite(failure_interval_upper_n)
            or not last_converged_n < failure_interval_upper_n <= target
            or not 2 <= failure_interval_substeps <= 8
        ):
            raise ValueError("invalid trusted-progress to failed-point refinement interval")
        width = failure_interval_upper_n - last_converged_n
        values.extend(
            last_converged_n + width * index / failure_interval_substeps
            for index in range(1, failure_interval_substeps + 1)
        )
    if last_converged_n and math.isfinite(last_converged_n) and last_converged_n > 0:
        values = [value for value in values if value > last_converged_n]
    values = sorted(set(float(value) for value in values))
    # Retain native continuation state within at most two solver runs. The old
    # absolute thresholds created four to seven fresh solvers for scaled or
    # phased variants and exhausted the run budget before reaching design load.
    cutoffs = (
        ()
        if profile == ContinuationProfile.ENGINEERING_PREVIEW
        else (target * 0.1,)
    )
    chunks: list[ContinuationChunk] = []
    lower = -math.inf
    for cutoff in (*cutoffs, math.inf):
        bucket = tuple(value for value in values if lower < value <= cutoff)
        if bucket:
            chunks.append(ContinuationChunk(values_n=bucket))
        lower = cutoff
    return ContinuationPlan(
        target_n=target,
        direction=spec.load_direction,
        chunks=tuple(chunks),
        max_solves=len(values),
        profile=profile,
        effective_solver_relative_tolerance=(
            max(spec.solver_relative_tolerance, 1.0e-2)
            if profile == ContinuationProfile.ENGINEERING_PREVIEW
            else spec.solver_relative_tolerance
        ),
        success_criteria=(
            (
                "target_load_reached",
                "solve_converged",
                "engineering_preview_audit_passed",
            )
            if profile == ContinuationProfile.ENGINEERING_PREVIEW
            else (
                "target_load_reached",
                "solve_converged",
                "strict_physics_audit_passed",
            )
        ),
    )
