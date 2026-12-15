"""M7.5.1: Planner Plan must close through Kernel, Registry and M5 Runtime."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from comsol_agent.v2.contracts import GoalSpec, Observation, RunStatus, SourceRef, StepStatus
from comsol_agent.v2.domains.bearing import (
    BearingPlanner,
    BearingSpec,
    BearingWorkflowTool,
    LoadDirection,
    bearing_extensions,
)
from comsol_agent.v2.domains.bearing.repair_executor import (
    BearingContactRepairExecutor,
)
from comsol_agent.v2.domains.bearing.segments import SegmentContextReader
from comsol_agent.v2.domains.bearing.workflow import CapabilityPin
from comsol_agent.v2.extensions import (
    CompatibilityPolicy,
    ExtensionKind,
    ExtensionLoader,
    ExtensionRegistry,
    PermissionPolicy,
    PermissionSet,
    RegistryToolExecutor,
    ResolutionContext,
)
from comsol_agent.v2.kernel import AgentKernel
from comsol_agent.v2.model_gateway import FakeBackend as FakeModelBackend
from comsol_agent.v2.model_gateway import ModelGateway
from comsol_agent.v2.repair import (
    ObservationRepairRouter,
    RepairExecutionContext,
    RepairStatus,
)
from comsol_agent.v2.runtime.comsol import (
    ArtifactStore,
    BackendCapabilities,
    ComsolRuntime,
    FakeWorkerExecutor,
)


class WorkflowBackend:
    capabilities = BackendCapabilities(
        backend="fake-workflow", backend_version="1", comsol_version="6.2", hard_cancel=True
    )

    def __init__(self) -> None:
        self.execution_catalog = None
        self.models: set[str] = set()
        self.calls: list[tuple[str, Any]] = []
        self.build_calls = 0
        self.spec = _SPEC
        self.outer_contact_scale = 1.0
        self.solve_error: Exception | None = None
        self.solve_failures_remaining = 0
        self.configured_point_n = self.spec.target_radial_load_n
        self.strategy_attempt = 0
        self.attempt_solve_count = 0
        self.fail_at_solve_by_attempt: dict[int, int] = {}
        self.solve_trace: list[tuple[int, int, float]] = []
        self.pointwise_continuation = False

    async def start(self) -> None:
        self.calls.append(("start", None))

    async def stop(self) -> None:
        self.models.clear()

    async def status(self) -> dict[str, Any]:
        return {"models": sorted(self.models)}

    async def create_model(self, model_name: str) -> None:
        self.calls.append(("create", model_name))
        self.models.add(model_name)

    async def load_model(self, model_name: str, path: Path) -> None:
        assert path.is_file()
        self.calls.append(("restore", model_name))
        self.models.add(model_name)

    async def save_model(self, model_name: str, path: Path) -> None:
        path.write_bytes(b"fake-mph:" + model_name.encode())

    async def close_model(self, model_name: str) -> None:
        self.models.discard(model_name)

    async def apply_parameters(self, model_name: str, parameters: dict[str, str]) -> None:
        self.calls.append(("parameters", dict(parameters)))

    async def execute_registered(
        self,
        model_name: str,
        extension_id: str,
        extension_version: str,
        extension_kind: str,
        capability: str,
        specification: dict[str, Any],
    ) -> dict[str, Any]:
        assert self.execution_catalog is not None
        self.calls.append(
            (
                "registered",
                (extension_id, extension_version, extension_kind, capability, specification),
            )
        )
        if capability == "bearing.cylindrical-roller.build":
            self.spec = BearingSpec.model_validate(specification)
        elif capability == "bearing.parameter-override":
            self.spec = BearingSpec.model_validate(specification["requested"])
        elif extension_kind == "solver_strategy":
            attempt = int(specification["attempt"])
            self.strategy_attempt = attempt
            self.attempt_solve_count = 0
            return {
                "attempt": attempt,
                "initialization_solve_count": 1 if attempt == 1 else 0,
                "adaptive_start_n": self.spec.target_radial_load_n * 0.01,
                "refinement": max(0, attempt - 1),
            }
        elif capability == "bearing.dynamic-load-continuation" and self.pointwise_continuation:
            if specification.get("operation") == "capture_progress_baseline":
                return {"protected_state_sha256": "fixture-baseline"}
            if specification.get("operation") == "verify_progress":
                return {
                    "observed_load_point_n": self.configured_point_n,
                    "actual_load_point_matches": True,
                    "stress_value": 1.0,
                    "displacement_value": 1.0,
                    "finite_stress": True,
                    "finite_displacement": True,
                    "protected_inputs_unchanged": True,
                }
            if "point_n" in specification:
                self.configured_point_n = float(specification["point_n"])
                return {"configured_point_n": self.configured_point_n}
            last = specification.get("last_converged_n")
            points = [0.01, 0.02, self.spec.target_radial_load_n]
            if last is not None:
                points = [point for point in points if point > float(last)]
            return {
                "execution_mode": "pointwise",
                "load_points_n": points,
                "point_timeout_seconds": 30.0,
                "profile": "engineering_preview",
                "effective_solver_relative_tolerance": 0.01,
            }
        return {"capability": capability, "pinned": True}

    async def build(self, model_name: str) -> dict[str, Any]:
        self.build_calls += 1
        self.calls.append(("build", model_name))
        return {"built": True}

    async def mesh(self, model_name: str) -> dict[str, Any]:
        self.calls.append(("mesh", model_name))
        return {"meshed": True}

    async def solve(self, model_name: str) -> dict[str, Any]:
        self.calls.append(("solve", model_name))
        self.attempt_solve_count += 1
        self.solve_trace.append(
            (self.strategy_attempt, self.attempt_solve_count, self.configured_point_n)
        )
        if self.fail_at_solve_by_attempt.get(self.strategy_attempt) == self.attempt_solve_count:
            self.fail_at_solve_by_attempt.pop(self.strategy_attempt)
            raise RuntimeError("nonlinear solver did not converge")
        if self.solve_failures_remaining:
            self.solve_failures_remaining -= 1
            raise RuntimeError("nonlinear solver did not converge")
        if self.solve_error is not None:
            raise self.solve_error
        return {"converged": True}

    async def evaluate(self, model_name: str, expressions: tuple[str, ...]) -> dict[str, Any]:
        return {
            expression: self.configured_point_n if expression == "radial_load" else 1.0
            for expression in expressions
        }

    async def export(self, model_name: str, target: Path) -> None:
        target.write_text("result\n", encoding="utf-8")

    async def audit(self, model_name: str) -> dict[str, Any]:
        spec = self.spec
        selections = {
            tag: {"entity_count": 1}
            for tag in (
                "sel_inner_raceway_contact",
                "sel_outer_raceway_contact",
                "sel_all_roller_inner_contacts",
                "sel_all_roller_outer_contacts",
                "sel_inner_bore_load_surface",
                "sel_outer_support_surface",
                *[f"sel_roller_{index}_body" for index in range(1, spec.roller_count + 1)],
            )
        }
        dataset = "dset-target"
        stress = {
            "success": True,
            "value": 45000.0,
            "expression": "solid.mises/1[Pa]",
            "base_expression": "solid.mises",
            "unit": "Pa",
            "dataset": dataset,
            "solution_number": 1,
            "node_kind": "MaxVolume",
            "source": "java:MaxVolume.getReal",
            "solution_bindings": [{"property": "solnum", "value": "1"}],
        }
        return {
            "passed": True,
            "selections": selections,
            "pairs": {
                "cp_all_rollers_inner": {
                    "source_named": "sel_all_roller_inner_contacts",
                    "destination_named": "sel_inner_raceway_contact",
                    "source_entity_count": 1,
                    "destination_entity_count": 1,
                },
                "cp_all_rollers_outer": {
                    "source_named": "sel_all_roller_outer_contacts",
                    "destination_named": "sel_outer_raceway_contact",
                    "source_entity_count": 1,
                    "destination_entity_count": 1,
                },
            },
            "metrics": {
                "returned_target_load_n": spec.target_radial_load_n,
                "applied_load_n": spec.target_radial_load_n,
                "support_reaction_n": spec.target_radial_load_n,
                "outer_contact_resultant_n": (
                    spec.target_radial_load_n * self.outer_contact_scale
                ),
                "stabilization_force_n": 0,
                "loaded_zone_direction": spec.load_direction.value,
            },
            "result_evidence": {
                "success": True,
                "dataset": dataset,
                "parameter_name": "radial_load",
                "parameter_expression": "radial_load/1[N]",
                "parameter_unit": "N",
                "selected_parameter_value_n": spec.target_radial_load_n,
                "solution_number": 1,
                "stress": stress,
                "displacement": {
                    **stress,
                    "value": 1e-7,
                    "expression": "solid.disp/1[m]",
                    "base_expression": "solid.disp",
                    "unit": "m",
                },
            },
            "native_plot": "plot.png",
            "native_plot_evidence": {
                "success": True,
                "expression": "solid.mises",
                "unit": "Pa",
                "dataset": dataset,
                "solution_number": 1,
                "numerical_max_pa": 45000.0,
            },
            "solver_evidence": {
                "requested": spec.solver_relative_tolerance,
                "bindings": [
                    {
                        "property": "stol",
                        "actual": spec.solver_relative_tolerance,
                    }
                ],
            },
            "solved_mph": "solved.mph",
        }


_SPEC = BearingSpec(
    roller_count=10,
    inner_diameter_mm=45,
    outer_diameter_mm=90,
    bearing_width_mm=20,
    roller_diameter_mm=7.5,
    roller_length_mm=17,
    pitch_radius_mm=34,
    inner_race_outer_radius_mm=29.5,
    outer_race_inner_radius_mm=38.5,
    cage_inner_radius_mm=29.8,
    cage_outer_radius_mm=38.2,
    cage_pocket_clearance_mm=0.3,
    radial_clearance_mm=1.5,
    roller_phase_deg=7.5,
    load_direction=LoadDirection.POSITIVE_X,
    target_radial_load_n=1.0,
)


def _registry() -> ExtensionRegistry:
    root = Path(__file__).resolve().parents[1]
    return ExtensionRegistry(
        ExtensionLoader(
            compatibility=CompatibilityPolicy(agent_version="2.0", comsol_version="6.2"),
            permissions=PermissionPolicy(
                PermissionSet(
                    filesystem="write", shell="none", comsol="solve", network="none"
                )
            ),
            trusted_manifest_roots=(root,),
            trusted_code_roots=(root,),
        )
    )


async def _setup(tmp_path: Path):
    backend = WorkflowBackend()
    runtime = ComsolRuntime(
        backend=backend,
        artifacts=ArtifactStore(tmp_path),
        worker=FakeWorkerExecutor(backend),
    )
    registry = _registry()
    for extension in bearing_extensions():
        await registry.register(extension)
    workflow = BearingWorkflowTool(runtime)
    await registry.register(workflow)
    snapshot = registry.snapshot()
    workflow.bind_snapshot(snapshot)
    return backend, snapshot


async def _plan(snapshot, goal: GoalSpec, current: BearingSpec | None, requested: BearingSpec):
    route = "deterministic_rebuild" if current is None else "parameter_override"
    capability = (
        "bearing.cylindrical-roller.build"
        if current is None
        else "bearing.parameter-override"
    )
    output = {
        "route": route,
        "rationale": "deterministic policy",
        "cited_context_ids": [],
        "requested_capabilities": [capability],
    }
    return await BearingPlanner(ModelGateway(FakeModelBackend([output]))).plan(
        goal=goal,
        requested=requested,
        current=current,
        registry_snapshot=snapshot,
        budget={"max_solves": 3},
    )


@pytest.mark.asyncio
async def test_fake_runtime_rebuild_closes_through_kernel_and_strict_audits(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        goal = GoalSpec(objective="build bearing", constraints={"model_id": "bearing-e2e"})
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(goal, planned.plan)
    finally:
        await snapshot.close()
    assert manifest.status == RunStatus.COMPLETED
    assert manifest.plan.steps[0].status == StepStatus.COMPLETE
    observation = manifest.action_records[0].observation
    assert observation.data["strict_audit_passed"] is True
    assert observation.data["engineering_preview_passed"] is True
    assert observation.data["accepted"] is True
    assert set(observation.data["audits"]) == {
        "bearing.geometry.audit",
        "bearing.selection.audit",
        "bearing.contact.audit",
        "bearing.physics.audit",
        "bearing.engineering-preview.audit",
    }
    assert backend.build_calls == 1
    assert any(call[0] == "registered" for call in backend.calls)
    assert manifest.checkpoints


@pytest.mark.asyncio
async def test_engineering_preview_completes_when_only_strict_balance_fails(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.outer_contact_scale = 0.5
    try:
        goal = GoalSpec(
            objective="build preview",
            constraints={
                "model_id": "bearing-preview",
                "acceptance_mode": "engineering_preview",
                "preview_policy": {
                    "expected_pa": 50000.0,
                    "relative_tolerance": 0.2,
                },
            },
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    assert manifest.status == RunStatus.COMPLETED
    assert observation.data["accepted"] is True
    assert observation.data["engineering_preview_passed"] is True
    assert observation.data["strict_audit_passed"] is False
    assert observation.data["audits"]["bearing.physics.audit"]["passed"] is False
    assert (
        observation.data["audits"]["bearing.engineering-preview.audit"]["passed"]
        is True
    )


@pytest.mark.asyncio
async def test_strict_mode_still_rejects_the_same_balance_failure(tmp_path: Path) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.outer_contact_scale = 0.5
    try:
        goal = GoalSpec(
            objective="build verified model",
            constraints={
                "model_id": "bearing-strict",
                "acceptance_mode": "strict_verified",
            },
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    assert manifest.status == RunStatus.FAILED
    assert observation.data["accepted"] is False
    assert observation.data["engineering_preview_passed"] is True
    assert observation.data["strict_audit_passed"] is False


@pytest.mark.asyncio
async def test_nonconvergence_remains_typed_and_retryable_through_registry(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.solve_error = RuntimeError("nonlinear solver did not converge")
    try:
        goal = GoalSpec(
            objective="build preview",
            constraints={
                "model_id": "bearing-preview-nonconvergence",
                "acceptance_mode": "engineering_preview",
            },
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    assert manifest.status == RunStatus.FAILED
    assert observation.error_class == "solve_or_convergence_error"
    assert observation.retryable is True
    assert observation.data["failure"]["code"] == "NON_CONVERGENCE"


@pytest.mark.asyncio
async def test_registered_contact_strategy_recovers_once_and_revalidates(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.solve_failures_remaining = 1
    workflow = snapshot.resolve(
        ExtensionKind.FUNCTION,
        "bearing.workflow.execute",
        ResolutionContext(domain="bearing"),
    )[0]
    workflow.failure_router = ObservationRepairRouter(
        snapshot,
        execution_context=RepairExecutionContext(
            agent_version=snapshot.agent_version,
            comsol_version=snapshot.comsol_version,
            builder_versions={"bearing.cylindrical-roller.builder": "1.0.0"},
            mandatory_gates=frozenset({"engineering_stress_preview"}),
        ),
        executor=BearingContactRepairExecutor(workflow.runtime, cores=4),
    )
    try:
        goal = GoalSpec(
            objective="recover preview contact solve",
            constraints={
                "model_id": "bearing-preview-repair",
                "acceptance_mode": "engineering_preview",
            },
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    assert manifest.status == RunStatus.COMPLETED
    assert observation.data["accepted"] is True
    repair = observation.data["repair"]
    assert repair["diagnosis"]["error_code"] == "NON_CONVERGENCE"
    assert repair["result"]["status"] == "completed"
    assert len(repair["result"]["attempts"]) == 1
    assert repair["result"]["attempts"][0]["candidate"]["extension_id"] == (
        "bearing.contact-nonconvergence"
    )
    assert repair["verification"]["data"]["gates"][
        "selected_acceptance_gate"
    ] is True
    assert any(
        call[0] == "registered" and call[1][2] == "solver_strategy"
        for call in backend.calls
    )


@pytest.mark.asyncio
async def test_contact_strategy_is_bounded_to_three_attempts_with_rollback(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.solve_failures_remaining = 3
    workflow = snapshot.resolve(
        ExtensionKind.FUNCTION,
        "bearing.workflow.execute",
        ResolutionContext(domain="bearing"),
    )[0]
    workflow.failure_router = ObservationRepairRouter(
        snapshot,
        execution_context=RepairExecutionContext(
            agent_version=snapshot.agent_version,
            comsol_version=snapshot.comsol_version,
            builder_versions={"bearing.cylindrical-roller.builder": "1.0.0"},
            mandatory_gates=frozenset({"engineering_stress_preview"}),
        ),
        executor=BearingContactRepairExecutor(workflow.runtime, cores=4),
    )
    try:
        goal = GoalSpec(
            objective="exercise bounded contact recovery",
            constraints={
                "model_id": "bearing-preview-three-repairs",
                "acceptance_mode": "engineering_preview",
            },
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    attempts = observation.data["repair"]["result"]["attempts"]
    assert manifest.status == RunStatus.COMPLETED
    assert len(attempts) == 3
    assert [item["candidate"]["payload"]["attempt"] for item in attempts] == [
        1,
        2,
        3,
    ]
    assert [item["rolled_back"] for item in attempts] == [True, True, False]
    assert attempts[-1]["success"] is True
    assert attempts[-1]["candidate"]["payload"]["mesh_coarsening_factor"] == 1.25
    for attempt in attempts:
        payload = attempt["candidate"]["payload"]
        assert set(payload["forbidden_mutations"]) == {
            "target_load",
            "geometry",
            "material",
            "contact_pairs",
            "result_values",
            "audit_thresholds",
        }


@pytest.mark.asyncio
async def test_contact_strategy_promotes_trusted_progress_across_candidates(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.pointwise_continuation = True
    backend.fail_at_solve_by_attempt = {0: 1, 1: 2}
    workflow = snapshot.resolve(
        ExtensionKind.FUNCTION,
        "bearing.workflow.execute",
        ResolutionContext(domain="bearing"),
    )[0]
    workflow.failure_router = ObservationRepairRouter(
        snapshot,
        execution_context=RepairExecutionContext(
            agent_version=snapshot.agent_version,
            comsol_version=snapshot.comsol_version,
            builder_versions={"bearing.cylindrical-roller.builder": "1.0.0"},
            mandatory_gates=frozenset({"engineering_stress_preview"}),
        ),
        executor=BearingContactRepairExecutor(workflow.runtime, cores=4),
    )
    try:
        goal = GoalSpec(
            objective="reuse trusted progress across solver candidates",
            constraints={"model_id": "bearing-progress-resume"},
        )
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()

    observation = manifest.action_records[0].observation
    repair = observation.data["repair"]
    histories = repair["verification_history"]
    assert len(histories) >= 2, backend.solve_trace
    first = histories[0]["data"]
    second = histories[1]["data"]
    assert first["progress_checkpoint"]
    assert first["transaction_checkpoint"] != first["progress_checkpoint"]
    first_runtime = first["runtime_result"]
    second_runtime = second["runtime_result"]
    last_progress_n = first_runtime["checkpoint"]["trust_evidence"]["load_point_n"]
    second_points = second_runtime["data"]["continuation"]["load_points"]
    assert second_points[0]["target_n"] > last_progress_n
    assert second_runtime["success"] is True


@pytest.mark.asyncio
async def test_failed_bounded_repairs_return_latest_failure_and_stop_raw_retry(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    backend.solve_failures_remaining = 8
    workflow = snapshot.resolve(
        ExtensionKind.FUNCTION, "bearing.workflow.execute", ResolutionContext(domain="bearing"),
    )[0]
    workflow.failure_router = ObservationRepairRouter(
        snapshot,
        execution_context=RepairExecutionContext(
            agent_version=snapshot.agent_version, comsol_version=snapshot.comsol_version,
            builder_versions={"bearing.cylindrical-roller.builder": "1.0.0"},
            mandatory_gates=frozenset({"engineering_stress_preview"}),
        ),
        executor=BearingContactRepairExecutor(workflow.runtime, cores=4),
    )
    try:
        goal = GoalSpec(objective="return latest repair failure")
        planned = await _plan(snapshot, goal, None, _SPEC)
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(goal, planned.plan)
    finally:
        await snapshot.close()
    observation = manifest.action_records[0].observation
    latest = observation.data["repair"]["verification_history"][-1]["data"]["runtime_result"]
    assert observation.data["runtime"]["run_id"] == latest["run_id"]
    assert observation.checkpoint == latest["checkpoint"]["manifest_path"]
    assert observation.retryable is False
    assert len(manifest.action_records) == 1


@pytest.mark.asyncio
async def test_explicit_initialization_requires_pinned_strategy_and_preserves_target(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        goal = GoalSpec(objective="explicit contact initialization")
        planned = await _plan(snapshot, goal, None, _SPEC)
        action = planned.plan.steps[0].action
        action.arguments["initialize_contact"] = True
        workflow = snapshot.resolve(
            ExtensionKind.FUNCTION, "bearing.workflow.execute", ResolutionContext(domain="bearing"),
        )[0]
        with pytest.raises(ValueError, match="missing pinned capability"):
            await workflow.execute(action, AgentKernel(RegistryToolExecutor(snapshot)).cancellation)
        assert backend.build_calls == 0
        extension = snapshot.resolve(
            ExtensionKind.SOLVER_STRATEGY, "repair", ResolutionContext(domain="bearing"),
        )[0]
        pin = CapabilityPin(
            extension_id=extension.manifest.id, extension_version=extension.manifest.version,
            extension_kind=ExtensionKind.SOLVER_STRATEGY, capability="repair",
        )
        action.arguments["bindings"].append(pin.model_dump(mode="json"))
        result = await AgentKernel(RegistryToolExecutor(snapshot)).run(goal, planned.plan)
        assert result.status == RunStatus.COMPLETED
        assert backend.spec.target_radial_load_n == _SPEC.target_radial_load_n
        calls = [value for name, value in backend.calls if name == "registered"]
        assert any(value[2] == "solver_strategy" for value in calls)
    finally:
        await snapshot.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route", ["deterministic_rebuild", "noop", "clarification", "parameter_override"],
)
async def test_explicit_initialization_rejects_resume_before_runtime(
    tmp_path: Path, route: str,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        goal = GoalSpec(objective="reject initialization on an existing checkpoint")
        planned = await _plan(snapshot, goal, None, _SPEC)
        action = planned.plan.steps[0].action
        action.arguments.update({
            "initialize_contact": True, "resume_checkpoint": "saved.json", "route": route,
        })
        workflow = snapshot.resolve(
            ExtensionKind.FUNCTION, "bearing.workflow.execute", ResolutionContext(domain="bearing"),
        )[0]
        with pytest.raises(ValueError, match="requires a fresh deterministic build"):
            await workflow.execute(action, AgentKernel(RegistryToolExecutor(snapshot)).cancellation)
        assert backend.build_calls == 0
        assert not backend.calls
    finally:
        await snapshot.close()


@pytest.mark.asyncio
async def test_override_carries_full_specs_restores_b_and_skips_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_segment_analysis(*args, **kwargs):
        pytest.fail("Parameter-only routing invoked the G2 research service")

    monkeypatch.setattr(SegmentContextReader, "analyze", unexpected_segment_analysis)
    backend, snapshot = await _setup(tmp_path)
    try:
        first_goal = GoalSpec(objective="build", constraints={"model_id": "bearing-stable"})
        first_plan = await _plan(snapshot, first_goal, None, _SPEC)
        first = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            first_goal, first_plan.plan
        )
        checkpoint = first.checkpoints[0]
        requested = _SPEC.model_copy(
            update={"target_radial_load_n": 10.0, "load_direction": LoadDirection.NEGATIVE_Y}
        )
        second_goal = GoalSpec(
            objective="change load",
            constraints={
                "model_id": "bearing-stable",
                "resume_checkpoint": checkpoint,
            },
        )
        second_plan = await _plan(snapshot, second_goal, _SPEC, requested)
        action = second_plan.plan.steps[0].action
        assert action.arguments["previous"]["target_radial_load_n"] == 1.0
        assert action.arguments["requested"]["target_radial_load_n"] == 10.0
        second = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            second_goal, second_plan.plan
        )
    finally:
        await snapshot.close()
    assert second.status == RunStatus.COMPLETED
    assert backend.build_calls == 1
    registered = [value for name, value in backend.calls if name == "registered"]
    assert any(value[3] == "bearing.parameter-override" for value in registered)
    assert any(name == "restore" for name, _ in backend.calls)


@pytest.mark.asyncio
async def test_forged_binding_and_permission_fail_before_comsol(tmp_path: Path) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        goal = GoalSpec(objective="build")
        planned = await _plan(snapshot, goal, None, _SPEC)
        action = planned.plan.steps[0].action
        calls_before = len(backend.calls)
        forged = action.model_copy(deep=True)
        forged.arguments["bindings"][0]["extension_version"] = "9.0.0"
        denied = action.model_copy(update={"permissions": frozenset({"shell:execute"})})
        executor = RegistryToolExecutor(snapshot)
        forged_observation = await executor.execute(forged, AgentKernel(executor).cancellation)
        denied_observation = await executor.execute(denied, AgentKernel(executor).cancellation)
    finally:
        await snapshot.close()
    assert not forged_observation.success
    assert forged_observation.error_class == "extension_failure"
    assert denied_observation.error_class == "permission_denied"
    assert len(backend.calls) == calls_before


@pytest.mark.asyncio
async def test_noop_executes_plan_without_any_comsol_call(tmp_path: Path) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        output = {
            "route": "noop",
            "rationale": "unchanged",
            "cited_context_ids": [],
            "requested_capabilities": ["bearing.workflow.execute"],
        }
        goal = GoalSpec(objective="keep model")
        planned = await BearingPlanner(
            ModelGateway(FakeModelBackend([output]))
        ).plan(
            goal=goal,
            requested=_SPEC,
            current=_SPEC,
            registry_snapshot=snapshot,
            budget={},
        )
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(
            goal, planned.plan
        )
    finally:
        await snapshot.close()
    assert manifest.status == RunStatus.COMPLETED
    assert manifest.action_records[0].observation.data["comsol_called"] is False
    assert backend.calls == []


@pytest.mark.asyncio
async def test_invalid_action_schema_and_capability_fail_before_comsol(
    tmp_path: Path,
) -> None:
    backend, snapshot = await _setup(tmp_path)
    try:
        goal = GoalSpec(objective="build")
        planned = await _plan(snapshot, goal, None, _SPEC)
        action = planned.plan.steps[0].action
        malformed = action.model_copy(deep=True)
        del malformed.arguments["requested"]
        forged = action.model_copy(deep=True)
        forged.arguments["bindings"][1]["capability"] = "bearing.forged.build"
        executor = RegistryToolExecutor(snapshot)
        malformed_observation = await executor.execute(
            malformed, AgentKernel(executor).cancellation
        )
        forged_observation = await executor.execute(
            forged, AgentKernel(executor).cancellation
        )
    finally:
        await snapshot.close()
    assert malformed_observation.error_class == "contract_violation"
    assert malformed_observation.exception_type == "InvalidExtensionInput"
    assert not forged_observation.success
    assert len(backend.calls) == 0


def test_llm_gate_has_no_legacy_subprocess_bypass() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "scripts" / "run_v2_llm_gate.py"
    ).read_text(encoding="utf-8")
    assert "import subprocess" not in source
    assert "subprocess.run" not in source
    assert "run_v2_bearing_gate.py" not in source
    assert "AgentKernel(RegistryToolExecutor(snapshot)).run" in source


@pytest.mark.asyncio
async def test_failed_observation_enters_bounded_m6_without_raw_retry(
    tmp_path: Path,
) -> None:
    _, snapshot = await _setup(tmp_path)
    try:
        observation = Observation(
            action_id="failed-action",
            success=False,
            status="timed_out",
            stage="bearing_workflow",
            error_class="timeout",
            retryable=False,
            data={
                "failure": {
                    "error_class": "timeout",
                    "code": "TIMEOUT",
                    "message": "solve exceeded 1200s",
                    "stage": "C_solve",
                    "retryable": True,
                    "termination_confirmed": False,
                    "causes": [
                        {
                            "exception_type": "WorkerTimeoutError",
                            "message": "solve exceeded 1200s",
                        }
                    ],
                }
            },
            source=SourceRef(kind="function", identifier="bearing.workflow.execute"),
        )
        routed = await ObservationRepairRouter(snapshot).route(
            observation, AgentKernel(RegistryToolExecutor(snapshot)).cancellation
        )
    finally:
        await snapshot.close()
    assert routed["bounded"] is True
    assert routed["raw_action_retry"] is False
    assert routed["diagnosis"]["error_code"] == "TIMEOUT"
    assert routed["diagnosis"]["allowed_repair_kinds"] == []
    assert routed["result"]["status"] == RepairStatus.USER_DECISION_REQUIRED.value
