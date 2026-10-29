"""Persist run evidence through governance without upgrading preview trust."""

from __future__ import annotations

import hashlib
from pathlib import Path

from comsol_agent.v2.contracts import ArtifactRef, RunManifest, RunStatus, SourceRef
from comsol_agent.v2.memory import (
    AuditGates,
    MemoryCompatibility,
    MemoryGovernance,
    MemoryLayer,
    MemoryProvenance,
    MemoryRecord,
    MemoryRepository,
    MemoryType,
    QueryCompatibility,
    VerifiedCase,
)

from .models import BearingSpec


def write_bearing_feedback(
    repository: MemoryRepository,
    *,
    manifest: RunManifest,
    evidence_path: Path,
    specification: BearingSpec,
    compatibility: QueryCompatibility,
) -> dict:
    """All new evidence is nominated; verified promotion remains a separate gate."""
    try:
        with evidence_path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        failed = manifest.status != RunStatus.COMPLETED
        record = MemoryRecord(
            id=f"bearing-feedback-{manifest.trace_id}",
            layer=MemoryLayer.EPISODIC,
            type=MemoryType.FAILURE_CASE if failed else MemoryType.OBSERVATION,
            summary=f"Bearing {manifest.trace_id}: {manifest.status.value}; "
            f"{manifest.goal.constraints.get('acceptance_mode', 'unknown')}",
            content_ref=str(evidence_path),
            structured={
                "requirement": manifest.goal.constraints.get("requirement"),
                "specification": specification.model_dump(mode="json"),
                "acceptance_mode": manifest.goal.constraints.get("acceptance_mode"),
                "promotion_eligible": False,
                "failure_reason": manifest.failure_reason,
                "checkpoints": manifest.checkpoints,
                "artifacts": [
                    ArtifactRef(uri=str(evidence_path), sha256=digest).model_dump(),
                    *(item.model_dump() for item in manifest.artifacts),
                ],
            },
            provenance=MemoryProvenance(
                run_id=manifest.trace_id,
                git_commit=manifest.versions.get("git"),
                code_hash=next(iter(manifest.code_hashes.values()), None),
                comsol_version=compatibility.comsol_version,
                agent_version=compatibility.agent_version or "2.0",
                agent_schema=manifest.schema_version,
                contract_version=specification.schema_version,
                producer=SourceRef(kind="run_manifest", identifier=manifest.trace_id),
            ),
            compatibility=MemoryCompatibility(
                domain="bearing",
                topology_signature=specification.topology_signature,
                comsol=f"=={compatibility.comsol_version}",
                agent_api=f"=={compatibility.agent_version}",
                builder_versions={k: f"=={v}" for k, v in compatibility.builder_versions.items()},
                contract_versions={k: f"=={v}" for k, v in compatibility.contract_versions.items()},
            ),
        )
        governance = MemoryGovernance(repository)
        strict_candidate = _strict_candidate(manifest, specification)
        if strict_candidate is not None:
            record = record.model_copy(
                update={
                    "type": MemoryType.VERIFIED_CASE,
                    "structured": strict_candidate,
                    "provenance": record.provenance.model_copy(
                        update={
                            "producer": SourceRef(
                                kind="auditor", identifier="bearing.physics.audit"
                            ),
                        }
                    ),
                }
            )
        governance.ingest(record)
        candidate = governance.nominate(record.id)
        return {
            "status": "written",
            "record_id": record.id,
            "type": record.type.value,
            "memory_status": candidate.status.value,
            "promotion_eligible": False,
            "evidence_sha256": digest,
        }
    except Exception as exc:
        return {"status": "failed", "error_type": type(exc).__name__, "message": str(exc)}


def _strict_candidate(manifest: RunManifest, spec: BearingSpec) -> VerifiedCase | None:
    if manifest.status != RunStatus.COMPLETED or (
        manifest.goal.constraints.get("acceptance_mode") != "strict_verified"
    ):
        return None
    strict = next((a for a in manifest.audits if a.get("kind") == "bearing_strict_physics"), {})
    if not strict.get("passed"):
        return None
    checks = {item["name"]: item.get("passed") is True for item in strict.get("checks", [])}
    runtime = next(
        (
            r.observation.data.get("runtime")
            for r in manifest.action_records
            if r.observation.data.get("runtime")
        ),
        {},
    )
    stages = (runtime or {}).get("stage_records", {})

    def stage_passed(key):
        return stages.get(key, {}).get("state") == "passed"

    artifacts = list(manifest.artifacts)
    code = Path(__file__).with_name("builder.py")
    with code.open("rb") as stream:
        code_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    gates = AuditGates(
        api=stage_passed("A_input_validation"),
        selections=all(
            any(a.get("kind") == kind and a.get("passed") is True for a in manifest.audits)
            for kind in ("bearing_selection", "bearing_contact")
        ),
        mesh=stage_passed("B_build"),
        solver=stage_passed("C_solve"),
        target_step=checks.get("result_target_step", False),
        load_balance=checks.get("applied_load", False),
        reaction_balance=checks.get("support_reaction_balance", False),
        contact_balance=checks.get("outer_contact_balance", False),
        stabilization_controlled=checks.get("stabilization_ratio", False),
        finite_results=checks.get("finite_stress", False)
        and checks.get("finite_displacement", False),
        native_results=checks.get("native_plot", False) and checks.get("solved_mph", False),
    )
    if not gates.all_passed():
        return None
    return VerifiedCase(
        original_request=manifest.goal.constraints.get("requirement") or manifest.goal.objective,
        normalized_request=spec.model_dump_json(),
        engineering_spec=spec.model_dump(mode="json"),
        topology_signature=spec.topology_signature,
        geometry_signature=spec.build_signature,
        physics_signature=spec.topology_signature,
        solver_signature=spec.build_signature,
        baseline_code=ArtifactRef(uri=str(code), sha256=code_hash),
        gates=gates,
        artifacts=artifacts,
        extension_versions=manifest.versions,
    )
