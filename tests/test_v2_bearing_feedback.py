import pytest

from comsol_agent.v2.contracts import Action, GoalSpec, Plan, PlanStep, RunManifest, RunStatus
from comsol_agent.v2.domains.bearing.memory_feedback import write_bearing_feedback
from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.domains.bearing.retrieval import (
    LocalMemoryReferences,
    retrieve_bearing_context,
)
from comsol_agent.v2.memory import MemoryRepository, QueryCompatibility


def test_preview_feedback_is_retrievable_but_never_executable(tmp_path):
    goal = GoalSpec(objective="preview", constraints={"acceptance_mode": "engineering_preview"})
    manifest = RunManifest(
        trace_id=goal.trace_id,
        goal=goal,
        status=RunStatus.COMPLETED,
        plan=Plan(
            goal_trace_id=goal.trace_id,
            steps=[PlanStep(description="build", action=Action(tool="bearing.workflow.execute"))],
        ),
    )
    path = tmp_path / "execution.json"
    path.write_text(manifest.model_dump_json())
    repo = MemoryRepository()
    compatibility = QueryCompatibility(comsol_version="6.2", agent_version="2.0")
    result = write_bearing_feedback(
        repo,
        manifest=manifest,
        evidence_path=path,
        specification=BearingSpec(),
        compatibility=compatibility,
    )
    assert result["status"] == "written"
    assert result["type"] == "observation"
    record = repo.require(result["record_id"])
    assert record.status.value == "candidate"
    assert not record.executable
    retrieved = retrieve_bearing_context(
        repo,
        run_id="next",
        requirement="preview",
        requested=BearingSpec(),
        current=None,
        compatibility=compatibility,
        acceptance_mode="engineering_preview",
        references=LocalMemoryReferences(tmp_path),
    )
    assert retrieved.context.observations[0].record_id == record.id
    path.write_text("tampered")
    assert not retrieve_bearing_context(
        repo,
        run_id="next",
        requirement="preview",
        requested=BearingSpec(),
        current=None,
        compatibility=compatibility,
        acceptance_mode="engineering_preview",
        references=LocalMemoryReferences(tmp_path),
    ).result.hits


def test_write_failure_is_observable_and_preserves_run_failure(tmp_path):
    goal = GoalSpec(objective="failure")
    manifest = RunManifest(
        trace_id=goal.trace_id,
        goal=goal,
        status=RunStatus.FAILED,
        failure_reason="original solver error",
        plan=Plan(
            goal_trace_id=goal.trace_id,
            steps=[PlanStep(description="build", action=Action(tool="build"))],
        ),
    )
    result = write_bearing_feedback(
        MemoryRepository(),
        manifest=manifest,
        evidence_path=tmp_path / "missing.json",
        specification=BearingSpec(),
        compatibility=QueryCompatibility(),
    )
    assert result["status"] == "failed"
    assert manifest.failure_reason == "original solver error"


@pytest.mark.asyncio
async def test_rejected_planner_writes_failure_without_starting_comsol(tmp_path):
    from comsol_agent.v2.memory import JsonMemoryRepository
    from comsol_agent.v2.web.bearing import BearingV2Driver
    from comsol_agent.v2.web.contracts import V2EventKind
    from comsol_agent.v2.web.session import RunControl, TurnRequest

    driver = BearingV2Driver(output_root=tmp_path)
    events = []

    async def reject(request, control, emit):
        await emit(
            V2EventKind.SPECIFICATION,
            "intake",
            "passed",
            "test",
            "parsed",
            {
                "specification": BearingSpec().model_dump(
                    mode="json", exclude={"topology_signature", "build_signature"}
                )
            },
        )
        raise ValueError("missing planner citation")

    async def emit(*args):
        events.append(args)

    driver._run = reject
    with pytest.raises(ValueError, match="missing planner citation"):
        await driver.run(
            TurnRequest("session", "turn", "requirement", "live", None, None), RunControl(), emit
        )
    record = JsonMemoryRepository(driver.memory_path).require("bearing-feedback-turn")
    assert record.type.value == "failure_case"
    assert record.structured["failure_reason"] == "ValueError: missing planner citation"
    assert events[-1][1] == "memory_sink"
