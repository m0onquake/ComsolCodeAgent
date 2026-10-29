"""Production bearing queries over the governed, local hybrid memory store."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from time import monotonic

from comsol_agent.v2.contracts import ArtifactRef, SourceRef
from comsol_agent.v2.contracts.models import ContractModel
from comsol_agent.v2.memory import (
    ContextPack,
    ContextPackBuilder,
    HybridRetriever,
    MemoryGovernance,
    MemoryRecord,
    MemoryRepository,
    MemoryStatus,
    QueryCompatibility,
    RepairCase,
    RetrievalQuery,
    RetrievalResult,
    VerifiedCase,
)

from .models import BearingSpec, classify_changes


class BearingRetrieval(ContractModel):
    run_id: str
    result: RetrievalResult
    context: ContextPack
    latency_ms: float


class LocalMemoryReferences:
    """Re-read current bytes; references never grant filesystem authority."""

    def __init__(self, workspace: Path, *artifact_roots: Path) -> None:
        self.workspace = workspace.resolve()
        self.roots = (self.workspace, *(path.resolve() for path in artifact_roots))

    def __call__(self, record: MemoryRecord) -> tuple[bool, list[str]]:
        references: dict[str, str | None] = {}
        if record.content_ref:
            references[record.content_ref] = None
        for citation in record.citations:
            if citation.uri:
                references[citation.uri] = None
        content = record.structured
        if isinstance(content, VerifiedCase):
            artifacts = [content.baseline_code, *content.artifacts]
        elif isinstance(content, RepairCase):
            artifacts = [content.patch_ref]
        else:
            try:
                artifacts = [
                    ArtifactRef.model_validate(item) for item in content.get("artifacts", [])
                ]
            except (TypeError, ValueError):
                return False, ["invalid artifact reference contract"]
        for artifact in artifacts:
            references[artifact.uri] = artifact.sha256
        reasons = []
        if not references:
            reasons.append("record has no readable provenance references")
        for uri, expected in references.items():
            path = Path(uri)
            path = (path if path.is_absolute() else self.workspace / path).resolve()
            if not any(path.is_relative_to(root) for root in self.roots):
                reasons.append(f"artifact outside permitted roots: {uri}")
                continue
            try:
                with path.open("rb") as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if expected and actual != expected:
                    reasons.append(f"artifact hash mismatch: {uri}")
            except OSError:
                reasons.append(f"artifact missing or unreadable: {uri}")
        return not reasons, reasons


def retrieve_bearing_context(
    repository: MemoryRepository,
    *,
    run_id: str,
    requirement: str,
    requested: BearingSpec,
    current: BearingSpec | None,
    compatibility: QueryCompatibility,
    acceptance_mode: str,
    references: LocalMemoryReferences,
) -> BearingRetrieval:
    changes = classify_changes(current, requested).model_dump(mode="json") if current else {}
    query = RetrievalQuery(
        text=json.dumps(
            {
                "requirement": requirement,
                "specification": requested.model_dump(mode="json", exclude={"provenance"}),
                "change_set": changes,
                "acceptance_mode": acceptance_mode,
                "versions": compatibility.model_dump(mode="json"),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
        domain=requested.domain,
        topology_signature=requested.topology_signature,
        parameters={
            key: float(value)
            for key, value in requested.model_dump().items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        },
        compatibility=compatibility,
        statuses=frozenset({MemoryStatus.VERIFIED, MemoryStatus.ACTIVE, MemoryStatus.CANDIDATE}),
        top_k=8,
    )
    started = monotonic()
    result = HybridRetriever(
        repository,
        reference_validator=references,
        governance=MemoryGovernance(repository),
    ).retrieve(query)
    observations = [
        ContextPackBuilder.observation(
            observation_id=hit.record.id,
            summary=hit.record.summary,
            source=SourceRef(
                kind="memory",
                identifier=hit.record.id,
                version=hit.record.schema_version,
                uri=hit.record.content_ref,
            ),
            data={
                "type": hit.record.type.value,
                "status": hit.record.status.value,
                "source_run_id": hit.record.provenance.run_id,
                "executable": False,
            },
        )
        for hit in result.hits
        if hit.record.type.value in {"observation", "failure_case", "candidate_case"}
    ]
    return BearingRetrieval(
        run_id=run_id,
        result=result,
        context=ContextPackBuilder().build(result, change_set=changes, observations=observations),
        latency_ms=(monotonic() - started) * 1000,
    )
