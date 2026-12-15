"""Read-only, evidence-bound component observations for the bearing planner."""

from __future__ import annotations

import hashlib
from pathlib import Path
from time import monotonic
from typing import Literal

from pydantic import Field

from comsol_agent.v2.contracts.models import ContractModel
from comsol_agent.v2.memory import (
    HybridRetriever,
    MemoryRepository,
    MemorySnapshot,
    MemoryStatus,
    MemoryType,
    QueryCompatibility,
    RetrievalQuery,
)

from .models import BearingSpec, ChangeRoute, classify_changes
from .retrieval import LocalMemoryReferences

ROOT = Path(__file__).resolve().parents[4]
INDEX = Path("examples/bearing_seeds/seed_memory.json")
# Trusted release pin. Publishing a new observation does not authorize its use in a prompt.
INDEX_SHA256 = "52467a3ba91b59aec41b5129365f7f9e28d03bf1f540f9a20903c7c04f3971cc"
Case = Literal["roller", "ring", "thermal"]
METRICS: dict[Case, str] = {
    "roller": "Hertz_peak_Pa",
    "ring": "inner_hoop_Pa",
    "thermal": "outer_heat_W",
}
TERMS: dict[Case, tuple[str, ...]] = {
    "thermal": ("导热", "热流", "温度", "传热", "thermal", "conduction"),
    "ring": ("内压", "配合压力", "过盈", "环向应力", "lamé", "lame", "hoop"),
    "roller": ("接触", "赫兹", "hertz", "contact"),
}


class ComponentReference(ContractModel):
    case: Case
    record_id: str
    run_id: str
    comsol_version: str
    entry: str
    summary: str = Field(max_length=400)
    evidence: str
    metric: str
    measured: float = Field(allow_inf_nan=False)
    reference: float = Field(allow_inf_nan=False)
    relative_error: float = Field(ge=0, allow_inf_nan=False)
    role: Literal["component_reference_only"] = "component_reference_only"
    executable: Literal[False] = False
    promotion_eligible: Literal[False] = False


class ComponentContext(ContractModel):
    schema_version: Literal["1.0"] = "1.0"
    index_sha256: str = INDEX_SHA256
    requested: list[Case] = Field(default_factory=list, max_length=2)
    items: list[ComponentReference] = Field(default_factory=list, max_length=2)
    rejected: dict[str, list[str]] = Field(default_factory=dict)
    latency_ms: float = 0


def topics(text: str, requested: BearingSpec, current: BearingSpec | None) -> list[Case]:
    if current and classify_changes(current, requested).route != ChangeRoute.DETERMINISTIC_REBUILD:
        return []
    normalized = text.strip().casefold()
    for label in METRICS:
        if normalized == label:
            return [label]
    explicit = [case for case, words in TERMS.items() if any(w in normalized for w in words)]
    # Cylindrical assemblies always involve roller contact. More specific questions take priority.
    return explicit[:2] or ["roller"]


def _lookup(
    snapshot: MemorySnapshot, root: Path, case: Case, text: str, versions: QueryCompatibility
) -> tuple[ComponentReference | None, list[str]]:
    signature = "component." + case
    records = [r for r in snapshot.records if r.compatibility.topology_signature == signature]
    if len(records) != 1:
        return None, ["missing_or_ambiguous_record"]
    # Scope the snapshot before hashing. Unrelated MPH files must not be read on this turn.
    result = HybridRetriever(
        MemoryRepository(MemorySnapshot(records=records)),
        reference_validator=LocalMemoryReferences(root),
    ).retrieve(
        RetrievalQuery(
            text=text or signature,
            domain="bearing",
            topology_signature=signature,
            compatibility=versions,
            statuses=frozenset({MemoryStatus.CANDIDATE}),
            types=frozenset({MemoryType.OBSERVATION}),
            top_k=1,
        )
    )
    if not result.hits:
        return None, [reason for r in result.rejected for reason in r.reasons] or ["no_match"]
    hit = result.hits[0]
    record = hit.record
    data = record.structured
    if (
        hit.executable
        or not hit.compatibility_checked
        or not hit.references_checked
        or not isinstance(data, dict)
        or data["case"] != case
        or data["promotion_eligible"] is not False
        or data["validation"] != "component_benchmark"
        or record.provenance.contract_version != "bearing-component-benchmark/1"
        or not all(v["passed"] is True for v in (*data["checks"].values(), *data["mesh"].values()))
    ):
        return None, ["invalid_component_evidence"]
    metric = METRICS[case]
    check = data["checks"][metric]
    return ComponentReference(
        case=case,
        record_id=record.id,
        run_id=record.provenance.run_id,
        comsol_version=record.provenance.comsol_version,
        entry=data["entry"],
        summary=record.summary,
        evidence=record.content_ref,
        metric=metric,
        measured=check["actual"],
        reference=check["reference"],
        relative_error=check["relative_error"],
    ), []


def component_context(
    root: Path | None,
    text: str,
    requested: BearingSpec,
    current: BearingSpec | None,
    compatibility: QueryCompatibility,
) -> ComponentContext:
    """No executable loading, status mutation or dependency on the active memory store."""
    if root is None:
        return ComponentContext(rejected={"index": ["disabled"]})
    cases = topics(text, requested, current)
    if not cases:
        return ComponentContext(rejected={"index": ["route_skipped"]})
    started = monotonic()
    report = ComponentContext(requested=cases)
    try:
        index = (root / INDEX).resolve(strict=True)
        if not index.is_relative_to(root.resolve()) or index.stat().st_size > 1_000_000:
            report.rejected["index"] = ["invalid_index"]
            return report
        payload = index.read_bytes()
        if hashlib.sha256(payload).hexdigest() != INDEX_SHA256:
            report.rejected["index"] = ["index_hash_mismatch"]
            return report
        snapshot = MemorySnapshot.model_validate_json(payload)
        for case in cases:
            try:
                item, reasons = _lookup(snapshot, root, case, text, compatibility)
                if item:
                    report.items.append(item)
                else:
                    report.rejected[case] = reasons
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                report.rejected[case] = [f"invalid_evidence:{type(exc).__name__}"]
    except (OSError, RuntimeError, ValueError) as exc:
        report.rejected["index"] = [f"unavailable:{type(exc).__name__}"]
    finally:
        report.latency_ms = (monotonic() - started) * 1000
    return report
