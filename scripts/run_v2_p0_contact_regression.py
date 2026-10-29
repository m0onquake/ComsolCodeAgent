"""Run fresh P0 bearing contact-stability cases without LLM or replay data."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shlex
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from comsol_agent.v2.contracts import Action, GoalSpec, Plan, PlanStep, RunStatus
from comsol_agent.v2.domains.bearing import (
    WORKFLOW_CAPABILITY,
    BearingAcceptanceMode,
    BearingSpec,
    BearingWorkflowTool,
    CapabilityPin,
    LoadDirection,
    bearing_extensions,
)
from comsol_agent.v2.domains.bearing.repair_executor import (
    BearingContactRepairExecutor,
)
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
from comsol_agent.v2.kernel import AgentKernel, BudgetLimits, CancellationToken, RunBudget
from comsol_agent.v2.repair import ObservationRepairRouter, RepairExecutionContext
from comsol_agent.v2.runtime.comsol import (
    ArtifactStore,
    BackendCapabilities,
    ComsolRuntime,
    ProcessComsolBackendProxy,
    RecyclableProcessWorkerExecutor,
    RuntimeStageEvent,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _medium(direction: LoadDirection) -> BearingSpec:
    return BearingSpec(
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
        load_direction=direction,
        target_radial_load_n=1.0,
        mesh_bulk_size_mm=5.0,
        mesh_contact_size_mm=2.4,
        provenance={"source": "P0 fresh four-direction regression"},
    )


def _small_positive_y() -> BearingSpec:
    return BearingSpec(
        roller_count=8,
        inner_diameter_mm=30,
        outer_diameter_mm=65,
        bearing_width_mm=15,
        roller_diameter_mm=6,
        roller_length_mm=13,
        pitch_radius_mm=25,
        inner_race_outer_radius_mm=22,
        outer_race_inner_radius_mm=28,
        cage_inner_radius_mm=22.2,
        cage_outer_radius_mm=27.8,
        cage_pocket_clearance_mm=0.2,
        radial_clearance_mm=0,
        roller_phase_deg=11.25,
        load_direction=LoadDirection.POSITIVE_Y,
        target_radial_load_n=0.2,
        mesh_bulk_size_mm=4,
        mesh_contact_size_mm=2,
        provenance={"source": "P0 known small +Y nonconvergence regression"},
    )


CASES = {
    "medium-pos-x": lambda: _medium(LoadDirection.POSITIVE_X),
    "medium-neg-x": lambda: _medium(LoadDirection.NEGATIVE_X),
    "medium-pos-y": lambda: _medium(LoadDirection.POSITIVE_Y),
    "medium-neg-y": lambda: _medium(LoadDirection.NEGATIVE_Y),
    "small-pos-y": _small_positive_y,
}


def _registry(comsol_version: str) -> ExtensionRegistry:
    return ExtensionRegistry(
        ExtensionLoader(
            compatibility=CompatibilityPolicy(
                agent_version="2.0", comsol_version=comsol_version
            ),
            permissions=PermissionPolicy(
                PermissionSet(
                    filesystem="write",
                    shell="none",
                    comsol="solve",
                    network="none",
                )
            ),
            trusted_manifest_roots=(PROJECT_ROOT,),
            trusted_code_roots=(PROJECT_ROOT,),
        )
    )


def _pin(
    snapshot: Any, kind: ExtensionKind, capability: str
) -> CapabilityPin:
    extension = snapshot.resolve(
        kind, capability, ResolutionContext(domain="bearing")
    )[0]
    return CapabilityPin(
        extension_id=extension.manifest.id,
        extension_version=extension.manifest.version,
        extension_kind=extension.manifest.kind,
        capability=capability,
    )


async def _run_case(arguments: argparse.Namespace, case_name: str) -> dict[str, Any]:
    spec = CASES[case_name]()
    run_token = uuid4().hex
    model_id = f"p0-{case_name}-{run_token[:12]}"
    run_id = f"p0.{case_name}.{run_token}"
    case_root = Path(arguments.output_root).resolve() / case_name / run_token
    case_root.mkdir(parents=True, exist_ok=False)
    source_hashes = {
        str(path.relative_to(PROJECT_ROOT)): _sha256(path)
        for path in sorted((PROJECT_ROOT / "comsol_agent" / "v2").rglob("*"))
        if path.is_file() and path.suffix in {".py", ".yaml"}
    }
    audit_root = case_root / "native_audit"
    registry = _registry(arguments.comsol_version)
    for extension in bearing_extensions():
        await registry.register(extension)
    backend = ProcessComsolBackendProxy(
        (
            "comsol_agent.v2.domains.bearing.process_backend:"
            "create_bearing_process_backend"
        ),
        factory_kwargs={
            "specification": _specification(spec),
            "audit_root": str(audit_root),
            "case_id": f"P0-{case_name}-{run_token[:8]}",
            "version": arguments.comsol_version,
            "cores": arguments.cores,
            "port": 0,
            "acceptance_mode": BearingAcceptanceMode.ENGINEERING_PREVIEW.value,
        },
        capabilities=BackendCapabilities(
            backend="MPh-process",
            backend_version="spawn-rpc-1",
            comsol_version=arguments.comsol_version,
            hard_cancel=True,
        ),
    )
    cancellation = CancellationToken()

    def stage_sink(event: RuntimeStageEvent) -> None:
        point = event.record.detail.get("load_point")
        update = {
            "occurred_at": datetime.now(UTC).isoformat(),
            "run_id": event.run_id,
            "stage": event.record.stage.value,
            "state": event.record.state.value,
            "load_point": point,
        }
        print(json.dumps({
            **update,
            "load_point": {
                name: point.get(name)
                for name in ("target_n", "status", "elapsed_seconds", "error")
            } if point else None,
        }, ensure_ascii=False, default=str), flush=True)
        with (case_root / "stage_events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(update, ensure_ascii=False, default=str) + "\n")
        if (
            arguments.diagnostic_stop_after_n is not None
            and point and point.get("status") == "passed"
            and float(point["target_n"]) >= arguments.diagnostic_stop_after_n
        ):
            cancellation.cancel("diagnostic load ceiling reached; target acceptance not attempted")

    runtime = ComsolRuntime(
        backend=backend,
        artifacts=ArtifactStore(case_root / "artifacts"),
        worker=RecyclableProcessWorkerExecutor(backend),
        stage_sink=stage_sink,
    )
    workflow = BearingWorkflowTool(runtime)
    await registry.register(workflow)
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--case",
        case_name,
        "--output-root",
        str(Path(arguments.output_root).resolve()),
        "--cores",
        str(arguments.cores),
        "--timeout-seconds",
        str(arguments.timeout_seconds),
        "--comsol-version",
        arguments.comsol_version,
    ]
    if arguments.diagnostic_stop_after_n is not None:
        command.extend(["--diagnostic-stop-after-n", str(arguments.diagnostic_stop_after_n)])
    if arguments.initialize_contact:
        command.append("--initialize-contact")
    started = datetime.now(UTC)
    started_monotonic = monotonic()
    manifest = None
    try:
        async with registry.snapshot() as snapshot:
            workflow.bind_snapshot(snapshot)
            workflow.failure_router = ObservationRepairRouter(
                snapshot,
                execution_context=RepairExecutionContext(
                    agent_version=snapshot.agent_version,
                    comsol_version=snapshot.comsol_version,
                    builder_versions={
                        "bearing.cylindrical-roller.builder": snapshot.versions[
                            "bearing.cylindrical-roller.builder"
                        ]
                    },
                    mandatory_gates=frozenset({"engineering_stress_preview"}),
                ),
                executor=BearingContactRepairExecutor(runtime, cores=arguments.cores),
            )
            pins = [
                _pin(snapshot, ExtensionKind.FUNCTION, WORKFLOW_CAPABILITY),
                _pin(
                    snapshot,
                    ExtensionKind.BUILDER,
                    "bearing.cylindrical-roller.build",
                ),
                _pin(
                    snapshot,
                    ExtensionKind.DETERMINISTIC_PATH,
                    "bearing.dynamic-load-continuation",
                ),
                *[
                    _pin(snapshot, ExtensionKind.AUDITOR, capability)
                    for capability in (
                        "bearing.geometry.audit",
                        "bearing.selection.audit",
                        "bearing.contact.audit",
                        "bearing.physics.audit",
                        "bearing.engineering-preview.audit",
                    )
                ],
            ]
            if arguments.initialize_contact:
                pins.append(_pin(snapshot, ExtensionKind.SOLVER_STRATEGY, "repair"))
            action = Action(
                tool=WORKFLOW_CAPABILITY,
                arguments={
                    "route": "deterministic_rebuild",
                    "run_id": run_id,
                    "model_id": model_id,
                    "requested": _specification(spec),
                    "bindings": [pin.model_dump(mode="json") for pin in pins],
                    "timeout_seconds": arguments.timeout_seconds,
                    "acceptance_mode": "engineering_preview",
                    "preview_policy": {},
                    "initialize_contact": arguments.initialize_contact,
                },
                permissions=frozenset({"comsol:solve", "filesystem:write"}),
                expected_output={"accepted": True},
            )
            goal = GoalSpec(
                objective=f"P0 fresh COMSOL engineering preview: {case_name}",
                constraints={
                    "mock": False,
                    "historical_artifacts": False,
                    "cores": arguments.cores,
                    "timeout_seconds": arguments.timeout_seconds,
                },
                acceptance=["engineering_stress_preview"],
                trace_id=run_id,
            )
            plan = Plan(
                goal_trace_id=run_id,
                steps=[PlanStep(description="Run pinned P0 bearing workflow", action=action)],
            )
            manifest = await AgentKernel(
                RegistryToolExecutor(snapshot),
                budget=RunBudget(
                    BudgetLimits(
                        max_actions=1,
                        max_repairs=3,
                        max_elapsed_seconds=arguments.timeout_seconds,
                    )
                ),
                cancellation=cancellation,
            ).run(goal, plan)
            manifest.versions.update(snapshot.versions)
    finally:
        await runtime.stop()
    finished = datetime.now(UTC)
    assert manifest is not None
    observation = (
        manifest.action_records[-1].observation if manifest.action_records else None
    )
    payload = observation.data if observation is not None else {}
    runtime_payload = payload.get("runtime") or {}
    repair = payload.get("repair") or {}
    histories = repair.get("verification_history") or []
    initial_runtime = repair.get("initial_runtime_result") or runtime_payload
    attempt_runs = [
        {
            "phase": "initial",
            "strategy_attempt": 0,
            "runtime": initial_runtime,
        }
    ]
    attempt_runs.extend(
        {
            "phase": "repair",
            "strategy_attempt": int((item.get("data") or {}).get("strategy_attempt", 0)),
            "runtime": (item.get("data") or {}).get("runtime_result") or {},
        }
        for item in histories
    )
    seen_run_ids: set[str] = set()
    unique_runs = []
    for item in attempt_runs:
        attempt_runtime = item["runtime"]
        attempt_run_id = str(attempt_runtime.get("run_id") or "")
        if not attempt_run_id or attempt_run_id in seen_run_ids:
            continue
        seen_run_ids.add(attempt_run_id)
        continuation = (attempt_runtime.get("data") or {}).get("continuation") or {}
        unique_runs.append(
            {
                "phase": item["phase"],
                "strategy_attempt": item["strategy_attempt"],
                "run_id": attempt_run_id,
                "success": bool(attempt_runtime.get("success")),
                "status": attempt_runtime.get("status"),
                "stages": attempt_runtime.get("stage_records") or {},
                "load_points": continuation.get("load_points") or [],
                "solve_count": int(continuation.get("solve_count", 0)),
                "elapsed_seconds": float(
                    (attempt_runtime.get("data") or {}).get("elapsed_seconds", 0.0)
                ),
                "failure": attempt_runtime.get("failure"),
                "checkpoint": attempt_runtime.get("checkpoint"),
                "solver_strategy": continuation.get("solver_strategy"),
            }
        )
    all_load_points = [
        {
            "run_id": item["run_id"],
            "strategy_attempt": item["strategy_attempt"],
            **point,
        }
        for item in unique_runs
        for point in item["load_points"]
    ]
    attempts = (repair.get("result") or {}).get("attempts") or []
    audit = (runtime_payload.get("data") or {}).get("audit") or {}
    result_evidence = audit.get("result_evidence") or {}
    native_plot_path = Path(str(audit.get("native_plot") or ""))
    solved = next(
        (
            item
            for item in runtime_payload.get("artifacts", [])
            if item.get("relative_path") == "solved.mph"
        ),
        None,
    )
    elapsed = monotonic() - started_monotonic
    terminal_runtime = attempt_runs[-1]["runtime"] if attempt_runs else runtime_payload
    failure = terminal_runtime.get("failure") or payload.get("failure")
    evidence = {
        "schema_version": "1.0",
        "case": case_name,
        "fresh_real_comsol": True,
        "mock_used": False,
        "historical_artifact_used": False,
        "acceptance_mode": "engineering_preview",
        "promotion_eligible": False,
        "success": manifest.status == RunStatus.COMPLETED,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "elapsed_seconds": elapsed,
        "cores": arguments.cores,
        "core_hours": elapsed * arguments.cores / 3600.0,
        "case_total_budget_seconds": arguments.timeout_seconds,
        "diagnostic_stop_after_n": arguments.diagnostic_stop_after_n,
        "initialize_contact": arguments.initialize_contact,
        "run_id": run_id,
        "model_name": model_id,
        "artifact_root": str(case_root),
        "specification": spec.model_dump(mode="json"),
        "implementation_sha256": source_hashes,
        "stages": _case_stages(initial_runtime, terminal_runtime),
        "attempt_runs": unique_runs,
        "load_points": all_load_points,
        "solve_count": sum(item["solve_count"] for item in unique_runs),
        "repair_count": len(attempts),
        "rollback_count": sum(bool(item.get("rolled_back")) for item in attempts),
        "repair": repair,
        "result": {
            "stress": result_evidence.get("stress"),
            "displacement": result_evidence.get("displacement"),
            "dataset": result_evidence.get("dataset"),
            "solution_number": result_evidence.get("solution_number"),
        },
        "native_plot": (
            {
                "path": str(native_plot_path),
                "sha256": _sha256(native_plot_path),
            }
            if native_plot_path.is_file()
            else None
        ),
        "solved_mph": (
            {"path": solved.get("path"), "sha256": solved.get("sha256")}
            if solved
            else None
        ),
        "failure": failure,
        "last_converged_point": _last_converged(all_load_points),
        "reproduction_command": shlex.join(command),
        "run_manifest": manifest.model_dump(mode="json"),
    }
    evidence_path = case_root / "p0_case_evidence.json"
    evidence_path.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    evidence["evidence_path"] = str(evidence_path)
    evidence["evidence_sha256"] = _sha256(evidence_path)
    return evidence


def _case_stages(
    initial_runtime: dict[str, Any], final_runtime: dict[str, Any]
) -> dict[str, Any]:
    initial = initial_runtime.get("stage_records") or {}
    final = final_runtime.get("stage_records") or {}
    return {
        "A_input_validation": initial.get("A_input_validation")
        or final.get("A_input_validation"),
        "B_build": initial.get("B_build") or final.get("B_build"),
        "C_solve": final.get("C_solve") or initial.get("C_solve"),
        "D_results_audit": final.get("D_results_audit")
        or initial.get("D_results_audit"),
    }


def _last_converged(points: list[dict[str, Any]]) -> dict[str, Any] | None:
    passed = [item for item in points if item.get("status") == "passed"]
    return passed[-1] if passed else None


def _specification(spec: BearingSpec) -> dict[str, Any]:
    return spec.model_dump(
        mode="json",
        exclude={"topology_signature", "build_signature", "provenance"},
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def _main(arguments: argparse.Namespace) -> int:
    selected = list(CASES) if arguments.case == "all" else [arguments.case]
    results = []
    for case_name in selected:
        result = await _run_case(arguments, case_name)
        results.append(result)
        print(json.dumps({
            name: result.get(name)
            for name in (
                "case", "success", "elapsed_seconds", "solve_count", "repair_count",
                "rollback_count", "last_converged_point", "failure", "evidence_path",
            )
        }, ensure_ascii=False, indent=2, default=str))
    index = {
        "schema_version": "1.0",
        "created_at": datetime.now(UTC).isoformat(),
        "fresh_real_comsol": True,
        "cases": results,
        "all_passed": all(item["success"] for item in results),
    }
    root = Path(arguments.output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    index_path = root / f"p0-index-{uuid4().hex}.json"
    index_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"index_path": str(index_path)}, ensure_ascii=False))
    return 0 if index["all_passed"] else 1


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=[*CASES, "all"], required=True)
    parser.add_argument("--output-root", default="reports/v2_p0_contact_regression")
    parser.add_argument("--cores", type=int, default=4)
    parser.add_argument("--timeout-seconds", type=float, default=5400)
    parser.add_argument("--comsol-version", default="6.2")
    parser.add_argument("--diagnostic-stop-after-n", type=float)
    parser.add_argument("--initialize-contact", action="store_true")
    raise SystemExit(asyncio.run(_main(parser.parse_args())))


if __name__ == "__main__":
    main()
