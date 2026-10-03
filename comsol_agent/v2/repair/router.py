"""Adapter that routes failed tool Observations through bounded M6 diagnosis/repair."""

from __future__ import annotations

from typing import Any

from comsol_agent.v2.contracts import Observation
from comsol_agent.v2.extensions import ExtensionSnapshot
from comsol_agent.v2.kernel import CancellationToken

from .diagnosis import DiagnosticService
from .models import Diagnosis, RepairCandidate, RepairExecutionContext, RepairExecutionLimits
from .orchestrator import RepairOrchestrator


class _UnavailableRepairExecutor:
    """Fail closed if a host exposes a repair candidate without an executor."""

    async def create_checkpoint(
        self, diagnosis: Diagnosis, candidate: RepairCandidate
    ) -> str:
        raise RuntimeError("no controlled repair executor is configured")

    async def apply(
        self, candidate: RepairCandidate, limits: RepairExecutionLimits
    ) -> None:
        raise RuntimeError("no controlled repair executor is configured")

    async def verify(
        self, candidate: RepairCandidate, trigger: Observation
    ) -> Observation:
        raise RuntimeError("no controlled repair executor is configured")

    async def rollback(self, checkpoint: str) -> None:
        raise RuntimeError("no controlled repair executor is configured")

    async def commit(self, checkpoint: str) -> None:
        raise RuntimeError("no controlled repair executor is configured")


class ObservationRepairRouter:
    """Diagnose every failed Observation and apply only registered bounded repairs."""

    def __init__(
        self,
        snapshot: ExtensionSnapshot,
        *,
        execution_context: RepairExecutionContext | None = None,
        executor: Any | None = None,
    ) -> None:
        self.diagnostics = DiagnosticService()
        self.orchestrator = RepairOrchestrator(
            diagnostics=self.diagnostics,
            snapshot=snapshot,
            executor=executor or _UnavailableRepairExecutor(),
            max_attempts_per_stage=3,
            max_llm_attempts=0,
            execution_context=execution_context,
        )

    def bind_execution(
        self,
        request: Any,
        cancellation: CancellationToken,
        *,
        initial_result: Any | None = None,
    ) -> None:
        binder = getattr(self.orchestrator.executor, "bind", None)
        if binder is not None:
            usage = binder(
                request,
                cancellation=cancellation,
                initial_result=initial_result,
            )
            if usage:
                self.orchestrator.account_solver_usage(
                    solves=int(usage.get("solves", 0)),
                    core_hours=float(usage.get("core_hours", 0.0)),
                )

    async def route(
        self, observation: Observation, cancellation: CancellationToken
    ) -> dict[str, Any]:
        diagnosis = self.diagnostics.from_observation(observation)
        result = await self.orchestrator.repair(
            observation, diagnosis, cancellation=cancellation
        )
        verification = getattr(self.orchestrator.executor, "last_verification", None)
        history = getattr(self.orchestrator.executor, "verification_history", ())
        return {
            "diagnosis": diagnosis.model_dump(mode="json"),
            "result": result.model_dump(mode="json"),
            "bounded": True,
            "raw_action_retry": False,
            "verification": (
                verification.model_dump(mode="json") if verification is not None else None
            ),
            "verification_history": [
                item.model_dump(mode="json") for item in history
            ],
        }
