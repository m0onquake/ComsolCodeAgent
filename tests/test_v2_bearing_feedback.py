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
