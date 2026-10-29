"""Controlled Runtime executor for the bearing contact solver strategy."""

from __future__ import annotations

from time import monotonic
from uuid import uuid4

from comsol_agent.v2.contracts import Observation, SourceRef
from comsol_agent.v2.kernel import CancellationToken
from comsol_agent.v2.repair import (
    Diagnosis,
    RepairCandidate,
    RepairExecutionLimits,
)
from comsol_agent.v2.runtime.comsol import ComsolRuntime, RuntimeResult, RuntimeRunRequest
from comsol_agent.v2.runtime.comsol.contracts import CheckpointKind, RuntimeStage


class BearingContactRepairExecutor:
    """Restore, execute, and verify only a pinned Solver Strategy candidate."""

    def __init__(self, runtime: ComsolRuntime, *, cores: int = 1) -> None:
        self.runtime = runtime
        self.cores = cores
        self.request: RuntimeRunRequest | None = None
        self.cancellation: CancellationToken | None = None
        self._candidate: RepairCandidate | None = None
        self._limits: RepairExecutionLimits | None = None
        self._rollback_checkpoint: str | None = None
        self._progress_checkpoint: str | None = None
        self._candidate_progress_checkpoint: str | None = None
        self.last_verification: Observation | None = None
        self.verification_history: list[Observation] = []
        self.last_runtime_result: RuntimeResult | None = None
        self.remaining_seconds = 0.0

    def bind(
        self,
        request: RuntimeRunRequest,
        *,
        cancellation: CancellationToken,
        initial_result: RuntimeResult | None = None,
    ) -> dict[str, float | int]:
        self.request = request
        self.cancellation = cancellation
        self._rollback_checkpoint = (
            initial_result.checkpoint.manifest_path
            if initial_result is not None and initial_result.checkpoint is not None
            else request.resume_checkpoint
        )
        self._progress_checkpoint = None
        if initial_result is not None and initial_result.checkpoint is not None and (
            initial_result.checkpoint.checkpoint_kind == CheckpointKind.PROGRESS
        ):
            self._progress_checkpoint = initial_result.checkpoint.manifest_path
        self._candidate_progress_checkpoint = None
        self.last_verification = None
        self.last_runtime_result = None
        self.verification_history.clear()
        elapsed = float((initial_result.data if initial_result else {}).get(
            "elapsed_seconds", 0.0
        ))
        self.remaining_seconds = max(0.0, request.timeout_seconds - elapsed)
        solves = int(
            ((initial_result.data if initial_result else {}).get("continuation") or {}).get(
                "solve_count", 0
            )
        )
        return {
            "solves": solves,
            "core_hours": elapsed * self.cores / 3600.0,
        }

    async def create_checkpoint(
        self, diagnosis: Diagnosis, candidate: RepairCandidate
    ) -> str:
        checkpoint_path = self._progress_checkpoint or diagnosis.compatible_checkpoint
        if checkpoint_path is None:
            raise RuntimeError("solver recovery requires a compatible checkpoint")
        checkpoint = self.runtime.inspect_checkpoint(checkpoint_path)
        if checkpoint.stage not in {RuntimeStage.BUILD, RuntimeStage.SOLVE}:
            raise RuntimeError("solver recovery checkpoint must be B or converged C")
        if checkpoint.stage == RuntimeStage.SOLVE and (
            checkpoint.checkpoint_kind != CheckpointKind.PROGRESS
            or not _trusted_progress(checkpoint.trust_evidence)
        ):
            raise RuntimeError("solver recovery refuses an untrusted C checkpoint")
        self._candidate_progress_checkpoint = None
        self._rollback_checkpoint = checkpoint.manifest_path
        return checkpoint.manifest_path

    async def apply(
        self, candidate: RepairCandidate, limits: RepairExecutionLimits
    ) -> None:
        if candidate.extension_id != "bearing.contact-nonconvergence":
            raise RuntimeError("executor refuses an unrecognized solver strategy")
        if limits.required_checkpoint != self._rollback_checkpoint:
            raise RuntimeError("orchestrator and executor checkpoint bindings differ")
        self._candidate = candidate
        self._limits = limits

    async def verify(
        self, candidate: RepairCandidate, trigger: Observation
    ) -> Observation:
        if self.request is None or self.cancellation is None:
            raise RuntimeError("repair executor is not bound to a Runtime request")
        if self._candidate is not candidate or self._limits is None:
            raise RuntimeError("repair candidate was not applied through this executor")
        if self.remaining_seconds <= 0:
            raise RuntimeError("case total time budget is exhausted before repair")
        if self._limits.max_solves is not None and self._limits.max_solves <= 0:
            raise RuntimeError("solver solve-attempt budget exhausted before repair")
        started = monotonic()
        attempt = int(candidate.payload["attempt"])
        options = dict(candidate.payload)
        if self.last_runtime_result is not None:
            previous_points = self.last_runtime_result.data.get("continuation", {}).get(
                "load_points", []
            )
            if previous_points and previous_points[-1].get("status") == "failed":
                options["failed_point_n"] = previous_points[-1]["target_n"]
        if self._rollback_checkpoint is not None:
            starting_checkpoint = self.runtime.inspect_checkpoint(self._rollback_checkpoint)
            if starting_checkpoint.stage == RuntimeStage.SOLVE:
                options["mesh_coarsening_factor"] = 1.0
        repair_request = self.request.model_copy(
            update={
                "run_id": f"{self.request.run_id}.repair{attempt}.{uuid4().hex[:8]}",
                "timeout_seconds": min(
                    self.remaining_seconds,
                    self._limits.core_hour_budget * 3600.0 / self.cores
                    if self._limits.core_hour_budget is not None
                    else self.remaining_seconds,
                ),
                "max_solve_attempts": self._limits.max_solves,
                "resume_checkpoint": self._rollback_checkpoint,
                "override_extension_id": None,
                "override_extension_version": None,
                "override_extension_capability": None,
                "solver_strategy_extension_id": candidate.extension_id,
                "solver_strategy_extension_version": candidate.extension_version,
                "solver_strategy_extension_capability": "repair",
                "solver_strategy_options": options,
                "solver_strategy_initialization_solves": 1 if attempt == 1 else 0,
            }
        )
        result = await self.runtime.run(repair_request, self.cancellation)
        elapsed = monotonic() - started
        self.remaining_seconds = max(0.0, self.remaining_seconds - elapsed)
        self.last_runtime_result = result
        if result.checkpoint is not None and (
            result.checkpoint.checkpoint_kind == CheckpointKind.PROGRESS
            and _trusted_progress(result.checkpoint.trust_evidence)
        ):
            current_load = _checkpoint_load(self._progress_checkpoint, self.runtime)
            candidate_load = float(result.checkpoint.trust_evidence["load_point_n"])
            if candidate_load > current_load:
                self._candidate_progress_checkpoint = result.checkpoint.manifest_path
        continuation = result.data.get("continuation", {})
        solves = int(continuation.get("solve_count", 0))
        load_points = continuation.get("load_points") or []
        target_reached = bool(
            result.success
            and (
                not load_points
                or load_points[-1].get("target_n")
                == float(self.request.specification["target_radial_load_n"])
            )
        )
        selected_gate = bool(result.success and result.data.get("audit", {}).get("passed"))
        gates = {
            gate: False for gate in self._limits.required_gates
        }
        gates.update(
            {
                "solve": bool(result.success),
                "audit": selected_gate,
                "selected_acceptance_gate": selected_gate,
                "engineering_stress_preview": selected_gate,
                "strict_physics_audit": selected_gate,
            }
        )
        criteria = {
            "target_load_reached": target_reached,
            "solve_converged": bool(result.success),
            "selected_acceptance_gate_passed": selected_gate,
        }
        success = bool(
            result.success
            and all(gates.get(gate) is True for gate in self._limits.required_gates)
            and all(
                criteria.get(criterion) is True
                for criterion in self._limits.success_criteria
            )
        )
        observation = Observation(
            action_id=trigger.action_id,
            success=success,
            status="completed" if success else "failed",
            stage="bearing_solver_strategy_verify",
            data={
                "gates": gates,
                "criteria": criteria,
                "usage": {
                    "solves": solves,
                    "core_hours": elapsed * self.cores / 3600.0,
                    "elapsed_seconds": elapsed,
                },
                "runtime_result": result.model_dump(mode="json"),
                "strategy_attempt": attempt,
                "transaction_checkpoint": self._rollback_checkpoint,
                "progress_checkpoint": self._candidate_progress_checkpoint,
            },
            error_class=(
                None
                if success
                else result.failure.error_class.value
                if result.failure
                else "physics_audit_failure"
            ),
            retryable=bool(result.failure and result.failure.retryable),
            checkpoint=(
                result.checkpoint.manifest_path
                if result.checkpoint is not None
                else self._rollback_checkpoint
            ),
            duration_ms=elapsed * 1000.0,
            source=SourceRef(
                kind="solver_strategy",
                identifier=candidate.extension_id or "bearing.contact-nonconvergence",
                version=candidate.extension_version,
            ),
        )
        self.last_verification = observation
        self.verification_history.append(observation)
        return observation

    async def rollback(self, checkpoint: str) -> None:
        restored = self.runtime.inspect_checkpoint(checkpoint)
        if restored.stage not in {RuntimeStage.BUILD, RuntimeStage.SOLVE}:
            raise RuntimeError("rollback checkpoint is no longer solver-compatible")
        self._rollback_checkpoint = restored.manifest_path
        if self._candidate_progress_checkpoint is not None:
            progress = self.runtime.inspect_checkpoint(
                self._candidate_progress_checkpoint
            )
            if (
                progress.checkpoint_kind == CheckpointKind.PROGRESS
                and _trusted_progress(progress.trust_evidence)
            ):
                self._progress_checkpoint = progress.manifest_path

    async def commit(self, checkpoint: str) -> None:
        if self.last_runtime_result is None or not self.last_runtime_result.success:
            raise RuntimeError("cannot commit an unsuccessful solver recovery")
        if self.last_runtime_result.checkpoint is not None:
            self._rollback_checkpoint = self.last_runtime_result.checkpoint.manifest_path


def _trusted_progress(evidence: dict[str, object]) -> bool:
    return all(
        evidence.get(name) is True
        for name in (
            "solve_converged",
            "actual_load_point_matches",
            "finite_stress",
            "finite_displacement",
            "builder_compatible",
            "strategy_compatible",
            "protected_inputs_unchanged",
        )
    )


def _checkpoint_load(path: str | None, runtime: ComsolRuntime) -> float:
    if path is None:
        return -1.0
    checkpoint = runtime.inspect_checkpoint(path)
    try:
        return float(checkpoint.trust_evidence["load_point_n"])
    except (KeyError, TypeError, ValueError):
        return -1.0
