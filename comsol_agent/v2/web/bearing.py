"""Production V2 cylindrical-bearing driver used by Web and CLI adapters."""

from __future__ import annotations

import asyncio
import hashlib
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from comsol_agent.cli.config import load_config
from comsol_agent.llm.router import create_provider
from comsol_agent.v2.contracts import Action, GoalSpec, Plan, PlanStep, RunManifest, RunStatus
from comsol_agent.v2.domains.bearing import (
    BearingAcceptanceMode,
    BearingNaturalLanguageIntake,
    BearingPlanner,
    BearingSpec,
    BearingWorkflowTool,
    EngineeringStressPolicy,
    IntakeStatus,
    ReviewedStrictAuditCollector,
    bearing_extensions,
)
from comsol_agent.v2.domains.bearing.agent_path import agent_path_extensions
from comsol_agent.v2.domains.bearing.memory_feedback import write_bearing_feedback
from comsol_agent.v2.domains.bearing.models import (
    BEARING_SCHEMA_VERSION,
    BUILDER_VERSION,
    ChangeRoute,
    classify_changes,
)
from comsol_agent.v2.domains.bearing.repair_executor import (
    BearingContactRepairExecutor,
)
from comsol_agent.v2.domains.bearing.requirements import (
    AUDITORS,
    BUILD,
    PARAMETER,
    CoverageStatus,
    RequirementRecord,
    ValueOrigin,
)
from comsol_agent.v2.domains.bearing.retrieval import (
    LocalMemoryReferences,
    retrieve_bearing_context,
)
from comsol_agent.v2.domains.bearing.seed_context import INDEX as SEED_INDEX
from comsol_agent.v2.domains.bearing.seed_context import ROOT as SEED_ROOT
from comsol_agent.v2.domains.bearing.seed_context import component_context
from comsol_agent.v2.extensions import (
    CompatibilityPolicy,
    ExtensionError,
    ExtensionKind,
    ExtensionLoader,
    ExtensionRegistry,
    PermissionPolicy,
    PermissionSet,
    RegistryToolExecutor,
    ResolutionContext,
)
from comsol_agent.v2.kernel import AgentKernel, BudgetLimits, EventBus, EventType, RunBudget
from comsol_agent.v2.memory import (
    JsonMemoryRepository,
    QueryCompatibility,
    RetrievalEvaluator,
    RetrievalOutcome,
)
from comsol_agent.v2.model_gateway import ModelGateway, ProviderBackend
from comsol_agent.v2.repair import ObservationRepairRouter, RepairExecutionContext
from comsol_agent.v2.runtime.comsol import (
    ArtifactStore,
    BackendCapabilities,
    Checkpoint,
    ComsolRuntime,
    InProcessWorkerExecutor,
    MphBackendAdapter,
    ProcessComsolBackendProxy,
    RecyclableProcessWorkerExecutor,
    RuntimeStage,
    RuntimeStageEvent,
)

from .contracts import FailureView, V2EventKind
from .session import Emit, RunControl, TurnRequest, TurnResult

_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def _model_id_for_checkpoint(checkpoint_path: str | None) -> str:
    if checkpoint_path is None:
        return f"m8-bearing-{uuid4().hex[:12]}"
    checkpoint = Checkpoint.model_validate_json(Path(checkpoint_path).read_text(encoding="utf-8"))
    if checkpoint.stage != RuntimeStage.BUILD:
        raise ValueError("Web parameter override requires a B_build checkpoint")
    model_id = checkpoint.provenance.model_id
    if not _MODEL_ID_PATTERN.fullmatch(model_id):
        raise ValueError("checkpoint provenance contains an invalid model_id")
    return model_id


class BearingV2Driver:
    """Natural language -> pinned plan -> Kernel -> Runtime -> strict audit."""

    def __init__(
        self,
        *,
        output_root: Path | str = "reports/v2_m8_web_evidence",
        comsol_version: str = "6.2",
        cores: int = 4,
        timeout_seconds: float = 5400,
        process_worker: bool = True,
        acceptance_mode: BearingAcceptanceMode | str = (BearingAcceptanceMode.ENGINEERING_PREVIEW),
        preview_policy: EngineeringStressPolicy | dict[str, Any] | None = None,
        memory_path: Path | str | None = None,
        seed_root: Path | None = SEED_ROOT,
        initialize_contact: bool = False,
    ) -> None:
        self.output_root = Path(output_root).resolve()
        self.comsol_version = comsol_version
        self.cores = cores
        self.timeout_seconds = timeout_seconds
        self.process_worker = process_worker
        self.memory_path = (
            Path(memory_path).resolve() if memory_path else self.output_root / "memory.json"
        )
        self.initialize_contact = initialize_contact
        self.seed_root = seed_root
        if any(
            self.memory_path == (root / SEED_INDEX).resolve()
            for root in (SEED_ROOT, self.seed_root)
            if root is not None
        ):
            raise ValueError("the component index cannot be a writable feedback store")
        self.acceptance_mode = BearingAcceptanceMode(acceptance_mode)
        self.preview_policy = EngineeringStressPolicy.model_validate(preview_policy or {})

    async def run(
        self,
        request: TurnRequest,
        control: RunControl,
        emit: Emit,
    ) -> TurnResult:
        parsed = None
        retrieval_trace = None

        async def capture(kind, phase, status, source, message, data):
            nonlocal parsed, retrieval_trace
            if kind == V2EventKind.SPECIFICATION and "specification" in data:
                parsed = data["specification"]
            if kind == V2EventKind.RETRIEVAL:
                retrieval_trace = {"kind": "retrieval", **data}
            return await emit(kind, phase, status, source, message, data)

        try:
            return await self._run(request, control, capture)
        except Exception as exc:
            root = self.output_root / request.session_id / request.turn_id
            if parsed is not None and not (root / "execution_manifest.json").exists():
                try:
                    goal = GoalSpec(
                        objective="Record rejected or interrupted bearing run",
                        trace_id=request.turn_id,
                        constraints={
                            "requirement": request.requirement,
                            "acceptance_mode": self.acceptance_mode.value,
                        },
                    )
                    manifest = RunManifest(
                        trace_id=goal.trace_id,
                        goal=goal,
                        status=RunStatus.FAILED,
                        failure_reason=f"{type(exc).__name__}: {exc}",
                        plan=Plan(
                            goal_trace_id=goal.trace_id,
                            steps=[
                                PlanStep(
                                    description="No executable plan accepted",
                                    action=Action(tool="bearing.planner"),
                                )
                            ],
                        ),
                    )
                    if retrieval_trace:
                        manifest.trace_events.append(retrieval_trace)
                    root.mkdir(parents=True, exist_ok=True)
                    path = root / "execution_manifest.json"
                    path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
                    feedback = write_bearing_feedback(
                        JsonMemoryRepository(self.memory_path),
                        manifest=manifest,
                        evidence_path=path,
                        specification=BearingSpec.model_validate(parsed),
                        compatibility=QueryCompatibility(
                            comsol_version=self.comsol_version,
                            agent_version="2.0",
                        ),
                    )
                    await emit(
                        V2EventKind.TOOL,
                        "memory_sink",
                        feedback["status"],
                        "v2.memory",
                        "Pre-execution failure feedback recorded.",
                        feedback,
                    )
                except Exception:
                    # Preserve the primary exception even when evidence writing fails.
                    pass
            raise

    async def _run(
        self,
        request: TurnRequest,
        control: RunControl,
        emit: Emit,
    ) -> TurnResult:
        config = load_config()
        provider = create_provider(
            config.llm.provider,
            model=config.llm.model,
            api_key=config.llm.api_key,
            base_url=config.llm.base_url,
        )
        model_trace: list[dict[str, Any]] = []
        gateway = ModelGateway(
            ProviderBackend(provider, provider_name=config.llm.provider),
            trace_sink=model_trace.append,
        )
        current = (
            BearingSpec.model_validate(request.current_specification)
            if request.current_specification
            else None
        )
        await emit(
            V2EventKind.SPECIFICATION,
            "intake",
            "running",
            "bearing.intake",
            "Parsing the natural-language engineering specification.",
            {"utterance": request.requirement},
        )
        intake = await BearingNaturalLanguageIntake(gateway).parse(
            [request.requirement], current=current, acceptance_mode=self.acceptance_mode.value
        )
        await self._emit_model_budget(emit, intake.model_response.model_dump(mode="json"))
        call_counts = {"planner": 0, "runtime": 0}
        registry = _registry(self.comsol_version)
        path_extensions = agent_path_extensions()
        if intake.status == IntakeStatus.READY and intake.specification is not None:
            try:
                for extension in [*bearing_extensions(), *path_extensions]:
                    await registry.register(extension)
                route = (
                    classify_changes(current, intake.specification).route
                    if current is not None else ChangeRoute.DETERMINISTIC_REBUILD
                )
                audit = AUDITORS[self.acceptance_mode.value]
                required = {
                    BUILD: ExtensionKind.BUILDER,
                    audit: ExtensionKind.AUDITOR,
                    "bearing.dynamic-load-continuation": ExtensionKind.DETERMINISTIC_PATH,
                }
                if route == ChangeRoute.PARAMETER_OVERRIDE:
                    required[PARAMETER] = ExtensionKind.DETERMINISTIC_PATH
                async with registry.snapshot() as snapshot:
                    for capability, kind in required.items():
                        candidates = snapshot.resolve(
                            kind, capability, ResolutionContext(domain="bearing")
                        )
                        resolved = len(candidates) == 1
                        if resolved:
                            selected = candidates[0].manifest
                            reason = f"已解析 {selected.id}@{selected.version}"
                        else:
                            reason = f"Registry 无法唯一解析 {capability}"
                            intake.status = IntakeStatus.UNSUPPORTED
                            intake.errors.append(reason)
                        is_audit = capability == audit
                        intake.coverage.records.append(RequirementRecord(
                            target_field="acceptance_mode" if is_audit else "route",
                            capability=capability,
                            value=self.acceptance_mode.value if is_audit else route.value,
                            source=ValueOrigin.DERIVED,
                            reason=reason,
                            status=(
                                CoverageStatus.COVERED if resolved else CoverageStatus.UNSUPPORTED
                            ),
                        ))
                if (
                    intake.status == IntakeStatus.READY
                    and route == ChangeRoute.NOOP
                    and self.acceptance_mode == BearingAcceptanceMode.STRICT_VERIFIED
                ):
                    reason = "strict_verified 需要本轮求解及审计证据，当前规格变化为 noop"
                    intake.status = IntakeStatus.CLARIFICATION
                    intake.errors.append(reason)
                    intake.coverage.records.append(RequirementRecord(
                        target_field="acceptance_mode", capability=audit,
                        value=self.acceptance_mode.value, source=ValueOrigin.DERIVED,
                        status=CoverageStatus.CLARIFICATION, reason=reason,
                    ))
            except ExtensionError as error:
                reason = f"Registry 无法启用轴承执行能力: {error}"
                intake.status = IntakeStatus.UNSUPPORTED
                intake.errors.append(reason)
                intake.coverage.records.append(RequirementRecord(
                    target_field="route", capability=BUILD, source=ValueOrigin.DERIVED,
                    status=CoverageStatus.UNSUPPORTED, reason=reason,
                ))
        if intake.status != IntakeStatus.READY or intake.specification is None:
            data = FailureView(
                error_class=f"intake_{intake.status.value}",
                message="; ".join(intake.errors or intake.clarification_questions),
                stage="intake",
                evidence={**intake.model_dump(mode="json"), "call_counts": call_counts.copy()},
            )
            await emit(
                V2EventKind.FAILURE,
                "intake",
                "failed",
                "bearing.intake",
                data.message,
                data.model_dump(mode="json"),
            )
            raise RuntimeError(data.message)
        specification = intake.specification
        specification_payload = _spec_payload(specification)
        await emit(
            V2EventKind.SPECIFICATION,
            "intake",
            "passed",
            "bearing.intake",
            "Specification parsed and locally validated.",
            {
                "specification": specification_payload,
                "provenance": {key: value.value for key, value in intake.provenance.items()},
                "coverage": intake.coverage.model_dump(mode="json"),
                "call_counts": call_counts.copy(),
            },
        )

        repository = JsonMemoryRepository(self.memory_path)
        compatibility = QueryCompatibility(
            comsol_version=self.comsol_version,
            agent_version="2.0",
            builder_versions={"bearing.cylindrical-roller.builder": BUILDER_VERSION},
            contract_versions={"bearing": BEARING_SCHEMA_VERSION},
        )
        retrieval = retrieve_bearing_context(
            repository,
            run_id=request.turn_id,
            requirement=request.requirement,
            requested=specification,
            current=current,
            compatibility=compatibility,
            acceptance_mode=self.acceptance_mode.value,
            references=LocalMemoryReferences(Path(__file__).resolve().parents[3], self.output_root),
        )
        context = retrieval.context
        components = await asyncio.to_thread(
            component_context,
            self.seed_root,
            request.requirement,
            specification,
            current,
            compatibility,
        )
        retrieval_data = {
            **retrieval.model_dump(mode="json"),
            "components": components.model_dump(mode="json"),
        }
        await emit(
            V2EventKind.RETRIEVAL,
            "retrieve",
            "passed",
            "v2.memory",
            f"Hybrid retrieval completed: {len(retrieval.result.hits)} hits, "
            f"{len(retrieval.result.rejected)} rejected. "
            f"Component references: {len(components.items)}.",
            retrieval_data,
        )
        goal = GoalSpec(
            objective="Build and evaluate the requested cylindrical roller bearing",
            constraints={
                "full_model_llm_rewrite": False,
                "model_id": _model_id_for_checkpoint(request.checkpoint),
                "timeout_seconds": self.timeout_seconds,
                "resume_checkpoint": request.checkpoint,
                "acceptance_mode": self.acceptance_mode.value,
                "preview_policy": self.preview_policy.model_dump(mode="json"),
                "initialize_contact": self.initialize_contact,
                "requirement": request.requirement,
            },
            acceptance=[
                (
                    "strict_physics_audit"
                    if self.acceptance_mode == BearingAcceptanceMode.STRICT_VERIFIED
                    else "engineering_stress_preview"
                )
            ],
            trace_id=request.turn_id,
        )
        runtime: ComsolRuntime | None = None

        async def stage_sink(stage_event: RuntimeStageEvent) -> None:
            record = stage_event.record
            if "termination_confirmed" in record.detail:
                control.report_termination(record.detail.get("termination_confirmed"))
            await emit(
                V2EventKind.COMSOL_STAGE,
                record.stage.value,
                record.state.value,
                "comsol.runtime",
                f"COMSOL {record.stage.value}: {record.state.value}",
                {
                    "run_id": stage_event.run_id,
                    "model_id": stage_event.model_id,
                    "detail": record.detail,
                    "started_at": record.started_at,
                    "finished_at": record.finished_at,
                },
            )

        if request.mode == "live":
            run_root = self.output_root / request.session_id
            audit_root = run_root / request.turn_id / "strict_audit"
            case_id = f"V2-M9-WEB-{request.turn_id[:8]}"
            if self.process_worker:
                backend = ProcessComsolBackendProxy(
                    (
                        "comsol_agent.v2.domains.bearing.process_backend:"
                        "create_bearing_process_backend"
                    ),
                    factory_kwargs={
                        "specification": specification_payload,
                        "audit_root": str(audit_root),
                        "case_id": case_id,
                        "version": self.comsol_version,
                        "cores": self.cores,
                        "port": 0,
                        "acceptance_mode": self.acceptance_mode.value,
                    },
                    capabilities=BackendCapabilities(
                        backend="MPh-process",
                        backend_version="spawn-rpc-1",
                        comsol_version=self.comsol_version,
                        hard_cancel=True,
                    ),
                )
                worker = RecyclableProcessWorkerExecutor(backend)
            else:
                collector = ReviewedStrictAuditCollector(
                    specification,
                    audit_root,
                    case_id=case_id,
                    acceptance_mode=self.acceptance_mode,
                )
                backend = MphBackendAdapter(
                    version=self.comsol_version,
                    cores=self.cores,
                    port=0,
                    auditor=collector,
                )
                worker = InProcessWorkerExecutor(backend)
            runtime = ComsolRuntime(
                backend=backend,
                artifacts=ArtifactStore(run_root),
                worker=worker,
                stage_sink=stage_sink,
            )
        workflow = BearingWorkflowTool(runtime or SimpleNamespace())
        await registry.register(workflow)
        manifest = None
        planner = None
        try:
            async with registry.snapshot() as snapshot:
                workflow.failure_router = ObservationRepairRouter(
                    snapshot,
                    execution_context=RepairExecutionContext(
                        agent_version=snapshot.agent_version,
                        comsol_version=snapshot.comsol_version,
                        mandatory_gates=frozenset(goal.acceptance),
                        builder_versions={
                            "bearing.cylindrical-roller.builder": snapshot.versions[
                                "bearing.cylindrical-roller.builder"
                            ]
                        },
                    ),
                    executor=(
                        BearingContactRepairExecutor(runtime, cores=self.cores)
                        if runtime is not None
                        else None
                    ),
                )
                call_counts["planner"] += 1
                await emit(
                    V2EventKind.BUDGET, "requirement_coverage", "recorded", "bearing.intake",
                    "Planning invocation recorded.", {"call_counts": call_counts.copy()},
                )
                planner = await BearingPlanner(gateway).plan(
                    goal=goal,
                    requested=specification,
                    current=current,
                    registry_snapshot=snapshot,
                    budget={"max_solves": 3, "max_llm_full_model_rewrites": 0},
                    context_pack=context,
                    components=components,
                )
                await self._emit_model_budget(emit, planner.model_response.model_dump(mode="json"))
                await emit(
                    V2EventKind.PLAN,
                    "plan",
                    "passed",
                    "bearing.planner",
                    f"Policy accepted route: {planner.route.value}",
                    {
                        "route": planner.route.value,
                        "change_set": (
                            planner.change_set.model_dump(mode="json")
                            if planner.change_set
                            else None
                        ),
                        "plan": planner.plan.model_dump(mode="json"),
                        "cited_context_ids": planner.cited_context_ids,
                        "cited_component_ids": planner.cited_component_ids,
                        "llm_full_model_rewrite": False,
                        "call_counts": call_counts.copy(),
                    },
                )
                if request.mode == "plan_only":
                    return TurnResult(specification=specification_payload)
                workflow.bind_snapshot(snapshot)
                for extension in path_extensions:
                    extension.bind_snapshot(snapshot)
                event_bus = EventBus(goal.trace_id)

                async def kernel_event(event) -> None:
                    await self._kernel_event(emit, event)

                event_bus.subscribe(kernel_event)
                budget = RunBudget(
                    BudgetLimits(
                        max_actions=10,
                        max_repairs=3,
                        max_elapsed_seconds=self.timeout_seconds,
                    )
                )
                manifest = await AgentKernel(
                    RegistryToolExecutor(snapshot),
                    budget=budget,
                    cancellation=control.cancellation,
                    event_bus=event_bus,
                ).run(goal, planner.plan)
                call_counts["runtime"] = workflow.runtime_calls
                await emit(
                    V2EventKind.BUDGET, "requirement_coverage", "recorded", "bearing.intake",
                    "Planning and runtime invocations recorded.",
                    {"call_counts": call_counts.copy()},
                )
                manifest.versions.update(dict(snapshot.versions))
                manifest.versions.update(
                    {
                        "agent": "2.0",
                        "comsol": self.comsol_version,
                        "bearing_schema": BEARING_SCHEMA_VERSION,
                        "git": subprocess.check_output(
                            ["git", "rev-parse", "HEAD"],
                            cwd=Path(__file__).resolve().parents[3],
                            text=True,
                        ).strip(),
                    }
                )
                for filename in (
                    "builder.py",
                    "workflow.py",
                    "memory_feedback.py",
                    "planner.py",
                    "seed_context.py",
                    "intake.py",
                    "requirements.py",
                ):
                    source = Path(__file__).resolve().parents[1] / "domains" / "bearing" / filename
                    with source.open("rb") as stream:
                        manifest.code_hashes[str(source)] = hashlib.file_digest(
                            stream, "sha256"
                        ).hexdigest()
                manifest.routing_decisions.append(planner.route.value)
                manifest.trace_events.append(
                    {
                        "kind": "intake",
                        "run_id": request.turn_id,
                        "data": {
                            **intake.model_dump(mode="json"),
                            "call_counts": call_counts.copy(),
                        },
                    }
                )
                manifest.trace_events.append(
                    {
                        "kind": "delivery_dag",
                        "run_id": request.turn_id,
                        "data": path_extensions[1].manifest.metadata["dag"],
                        "executed_actions": [r.action.action_id for r in manifest.action_records],
                    }
                )
                manifest.trace_events.append({"kind": "retrieval", **retrieval_data})
                manifest.retrievals.extend(item.source for item in context.observations)
                snapshot_budget = budget.snapshot()
                outcome = RetrievalOutcome(
                    query_id=request.turn_id,
                    retrieved_ids=[hit.record.id for hit in retrieval.result.hits],
                    adopted_ids=planner.cited_context_ids,
                    execution_attempted=bool(manifest.action_records),
                    execution_success=manifest.status == RunStatus.COMPLETED,
                    audit_passed=(
                        manifest.status == RunStatus.COMPLETED
                        if self.acceptance_mode == BearingAcceptanceMode.STRICT_VERIFIED
                        else None
                    ),
                    latency_ms=retrieval.latency_ms,
                )
                RetrievalEvaluator(repository).record(outcome)
                manifest.trace_events.append(
                    {
                        "kind": "retrieval_outcome",
                        "data": outcome.model_dump(mode="json"),
                        "cited_component_ids": planner.cited_component_ids,
                    }
                )
                evidence_root = self.output_root / request.session_id / request.turn_id
                evidence_root.mkdir(parents=True, exist_ok=True)
                evidence_path = evidence_root / "execution_manifest.json"
                evidence_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
                feedback = write_bearing_feedback(
                    repository,
                    manifest=manifest,
                    evidence_path=evidence_path,
                    specification=specification,
                    compatibility=compatibility,
                )
                manifest.trace_events.append({"kind": "memory_feedback", "data": feedback})
                (evidence_root / "run_manifest.json").write_text(
                    manifest.model_dump_json(indent=2), encoding="utf-8"
                )
                await emit(
                    V2EventKind.TOOL,
                    "memory_sink",
                    feedback["status"],
                    "v2.memory",
                    "Governed memory feedback recorded.",
                    feedback,
                )
                await emit(
                    V2EventKind.BUDGET,
                    "kernel",
                    "recorded",
                    "agent.kernel",
                    "Kernel budget usage updated.",
                    {
                        "actions_used": snapshot_budget.actions_used,
                        "repairs_used": snapshot_budget.repairs_used,
                        "elapsed_seconds": snapshot_budget.elapsed_seconds,
                        "limits": {
                            "max_actions": snapshot_budget.limits.max_actions,
                            "max_repairs": snapshot_budget.limits.max_repairs,
                            "max_elapsed_seconds": (snapshot_budget.limits.max_elapsed_seconds),
                        },
                    },
                )
        finally:
            if runtime is not None:
                await runtime.stop()
        assert planner is not None
        assert manifest is not None
        for repair in manifest.repairs:
            await emit(
                V2EventKind.REPAIR,
                "repair",
                repair.outcome or "recorded",
                repair.source or "agent.kernel",
                f"Repair attempt {repair.attempt}: {repair.error_class}",
                repair.model_dump(mode="json"),
            )
        for audit in manifest.audits:
            await emit(
                V2EventKind.AUDIT,
                "D_results_audit",
                "passed" if audit.get("passed") else "failed",
                str(audit.get("auditor_id") or "bearing.auditor"),
                str(audit.get("summary") or "Strict audit evidence recorded."),
                audit,
            )
        if manifest.status != RunStatus.COMPLETED:
            observation = (
                manifest.action_records[-1].observation if manifest.action_records else None
            )
            runtime_failure = (observation.data.get("failure") if observation else None) or {}
            failure = FailureView(
                error_class=(
                    str(observation.error_class)
                    if observation and observation.error_class
                    else "run_failed"
                ),
                message=manifest.failure_reason or "V2 run failed",
                stage=manifest.current_stage,
                code=runtime_failure.get("code"),
                retryable=bool(observation and observation.retryable),
                termination_confirmed=runtime_failure.get("termination_confirmed"),
                evidence={
                    "manifest_status": manifest.status.value,
                    "observation": observation.model_dump(mode="json") if observation else None,
                    "repairs": [item.model_dump(mode="json") for item in manifest.repairs],
                },
            )
            await emit(
                V2EventKind.FAILURE,
                str(manifest.current_stage),
                "failed",
                "agent.kernel",
                failure.message,
                failure.model_dump(mode="json"),
            )
            raise RuntimeError(failure.message)
        runtime_artifacts = _runtime_artifact_index(manifest)
        artifacts = []
        for item in manifest.artifacts:
            runtime_item = runtime_artifacts.get(item.uri, {})
            artifacts.append(
                {
                    "artifact_id": item.sha256 or uuid4().hex,
                    "name": Path(item.uri).name,
                    "uri": item.uri,
                    "media_type": item.media_type,
                    "sha256": item.sha256,
                    "stage": runtime_item.get("stage"),
                    "size_bytes": runtime_item.get("size_bytes"),
                }
            )
        native_plot = _native_plot_artifact(manifest)
        if native_plot is not None:
            artifacts.append(native_plot)
        return TurnResult(
            specification=specification_payload,
            checkpoint=manifest.checkpoints[-1] if manifest.checkpoints else request.checkpoint,
            manifest=manifest.model_dump(mode="json"),
            artifacts=artifacts,
        )

    @staticmethod
    async def _emit_model_budget(emit: Emit, response: dict[str, Any]) -> None:
        usage = response.get("usage") or {}
        await emit(
            V2EventKind.BUDGET,
            "llm",
            "recorded",
            "model_gateway",
            "Model usage recorded.",
            {
                "llm_prompt_tokens": usage.get("prompt_tokens", usage.get("input_tokens", 0)),
                "llm_completion_tokens": usage.get(
                    "completion_tokens", usage.get("output_tokens", 0)
                ),
                "llm_total_tokens": usage.get("total_tokens", 0),
                "provider": response.get("provider"),
                "model": response.get("model"),
                "request_id": response.get("request_id"),
            },
        )

    @staticmethod
    async def _kernel_event(emit: Emit, event) -> None:
        payload = dict(event.payload)
        if event.event_type == EventType.ACTION_STARTED:
            await emit(
                V2EventKind.TOOL,
                str(event.stage),
                "running",
                "agent.kernel",
                f"Executing {payload.get('tool')}",
                payload,
            )
        elif event.event_type == EventType.OBSERVATION_RECORDED:
            await emit(
                V2EventKind.TOOL,
                str(event.stage),
                "passed" if payload.get("success") else "failed",
                "agent.kernel",
                "Structured tool Observation recorded.",
                payload,
            )
        elif event.event_type == EventType.REPAIR_SCHEDULED:
            await emit(
                V2EventKind.REPAIR,
                str(event.stage),
                "scheduled",
                "agent.kernel",
                "Bounded repair scheduled.",
                payload,
            )
        elif event.event_type == EventType.BUDGET_EXHAUSTED:
            await emit(
                V2EventKind.BUDGET,
                str(event.stage),
                "failed",
                "agent.kernel",
                "Budget exhausted.",
                payload,
            )


def _registry(comsol_version: str) -> ExtensionRegistry:
    root = Path(__file__).resolve().parents[4]
    loader = ExtensionLoader(
        compatibility=CompatibilityPolicy(agent_version="2.0", comsol_version=comsol_version),
        permissions=PermissionPolicy(
            PermissionSet(filesystem="write", shell="none", comsol="solve", network="none")
        ),
        trusted_manifest_roots=(root,),
        trusted_code_roots=(root,),
    )
    return ExtensionRegistry(loader)


def _spec_payload(specification: BearingSpec) -> dict[str, Any]:
    return specification.model_dump(mode="json", exclude={"topology_signature", "build_signature"})


def _runtime_artifact_index(manifest) -> dict[str, dict[str, Any]]:
    if not manifest.action_records:
        return {}
    runtime = manifest.action_records[-1].observation.data.get("runtime") or {}
    return {
        str(item.get("path")): item for item in runtime.get("artifacts", []) if item.get("path")
    }


def _native_plot_artifact(manifest) -> dict[str, Any] | None:
    for audit in manifest.audits:
        if audit.get("kind") != "bearing_strict_physics":
            continue
        path = Path(
            str(
                ((audit.get("evidence") or {}).get("native_plot_evidence") or {}).get(
                    "filepath", ""
                )
            )
        )
        if not path.is_file():
            return None
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return {
            "artifact_id": digest.hexdigest(),
            "name": path.name,
            "uri": str(path.resolve()),
            "media_type": "image/png",
            "sha256": digest.hexdigest(),
            "stage": "D_results_audit",
            "size_bytes": path.stat().st_size,
        }
    return None
