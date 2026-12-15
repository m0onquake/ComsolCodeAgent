"""Domain-owned, opt-in read-only context for reviewed bearing segments."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path, PurePosixPath
from typing import Any

from comsol_agent.v2.tools.workspace import Workspace

from .models import BEARING_SCHEMA_VERSION, BUILDER_VERSION, BearingSpec
from .segment_contracts import SegmentDiagnostic, SegmentSourceSnapshot, SegmentSpec
from .segment_source import (
    ASSET_PATH,
    BUILDER_PATH,
    HOST_REVIEW,
    REVIEW_VERSION,
    SourceAnalysisError,
    inspect_selection_contact,
)
from .verified_asset import ASSET_SHA256

COMPATIBILITY = (
    f"bearing-spec/{BEARING_SCHEMA_VERSION}",
    f"bearing.cylindrical-roller.builder/{BUILDER_VERSION}",
    REVIEW_VERSION,
    f"reviewed-model/{ASSET_SHA256}",
)
_PROVENANCE = "docs/v2/adr/0021-bearing-segment-source-context.md"


def _segment(
    segment_id: str,
    responsibility: str,
    symbols: tuple[str, ...],
    dependencies: tuple[str, ...],
    inputs: tuple[str, ...],
    outputs: tuple[str, ...],
    protected: tuple[str, ...],
    validators: tuple[str, ...],
    editable: tuple[str, ...] = (),
) -> SegmentSpec:
    return SegmentSpec(
        segment_id,
        responsibility,
        "1.0",
        BUILDER_PATH,
        symbols,
        dependencies,
        inputs,
        outputs,
        editable,
        protected,
        validators,
        _PROVENANCE,
        COMPATIBILITY,
        research_enabled=bool(editable),
    )


REGISTRY = (
    _segment(
        "parameters",
        "BearingSpec parameters and engineering units",
        ("deterministic_model_code",),
        (),
        ("BearingSpec",),
        ("parameters",),
        ("Explicit user values, units, derived dimensions and solver tolerance.",),
        ("BearingSpec",),
    ),
    _segment(
        "geometry",
        "Three-dimensional entities and assembly",
        ("_specialize_reviewed_topology",),
        ("parameters",),
        ("parameters",),
        ("geometry_exports",),
        ("Cage layout, partition topology, assembly finalization and named exports.",),
        ("audit_built_geometry",),
    ),
    _segment(
        "selection_contact",
        "Named selections, pair endpoints and contact bindings",
        ("_complete_cylindrical_boundary_selections", "_specialize_reviewed_selection_boxes"),
        ("geometry",),
        ("geometry_exports",),
        ("named_selections", "contact_pairs", "couplings"),
        (
            "Preserve comp1, geom1, geometry exports and roller indexing.",
            "Preserve selection tags, entity dimensions and full cylindrical coverage.",
            "Preserve pair tags, roller source, raceway destination and solid Contact bindings.",
            "Keep runtime entity counts, boundary areas and manual pair verification as gates.",
            "Preserve BearingSpec, load, solver tolerance, audit thresholds and bundled asset.",
        ),
        ("audit_built_geometry", "BearingSelectionAuditor", "BearingContactAuditor"),
        ("_complete_cylindrical_boundary_selections", "_specialize_reviewed_selection_boxes"),
    ),
    _segment(
        "material_boundary",
        "Material, supports and loading",
        ("deterministic_model_code",),
        ("parameters", "selection_contact"),
        ("parameters", "named_selections", "contact_pairs"),
        ("solid_physics",),
        ("Load direction, material constants, support and stabilization.",),
        ("BearingPhysicalAuditor",),
    ),
    _segment(
        "mesh_study",
        "Contact mesh, study and continuation",
        ("deterministic_model_code",),
        ("selection_contact", "material_boundary"),
        ("named_selections", "solid_physics"),
        ("target_solution",),
        ("Contact refinement, solver tolerance and target solution identity.",),
        ("engineering_preview_report",),
    ),
    _segment(
        "postprocessing",
        "Target solution results and native plots",
        ("build_plan",),
        ("mesh_study", "selection_contact"),
        ("target_solution", "couplings"),
        ("results",),
        ("Dataset and solution identity, expressions and audit gates.",),
        ("BearingPhysicalAuditor", "engineering_preview_report"),
    ),
)

# Capabilities are fixed by the reviewed host catalog, even with a custom host-supplied registry.
_TARGETS = {(entry.path, symbol) for entry in REGISTRY for symbol in entry.symbols}
_RESEARCH = next(entry for entry in REGISTRY if entry.research_enabled)


class SegmentRegistryError(ValueError):
    def __init__(self, code: str, segment_id: str, detail: str) -> None:
        self.code = code
        self.segment_id = segment_id
        super().__init__(detail)


def validate_segments(registry: Sequence[SegmentSpec]) -> None:
    entries: dict[str, SegmentSpec] = {}
    producers: dict[str, str | None] = {"BearingSpec": None}
    for entry in registry:
        key = entry.segment_id
        if key in entries:
            raise SegmentRegistryError("duplicate_segment", key, key)
        entries[key] = entry
        for output in entry.outputs:
            if output in producers:
                raise SegmentRegistryError("duplicate_output", key, output)
            producers[output] = key
        path = PurePosixPath(entry.path)
        if path.is_absolute() or ".." in path.parts:
            raise SegmentRegistryError("path_outside_workspace", key, entry.path)
        if not entry.symbols or any((entry.path, sym) not in _TARGETS for sym in entry.symbols):
            raise SegmentRegistryError("unregistered_target", key, entry.path)
        if (
            not set(entry.editable_symbols) <= set(_RESEARCH.editable_symbols)
            or not set(entry.editable_symbols) <= set(entry.symbols)
            or entry.research_enabled
            and (key != _RESEARCH.segment_id or entry.symbols != _RESEARCH.symbols)
            or entry.editable_symbols
            and not entry.research_enabled
        ):
            raise SegmentRegistryError("invalid_scope", key, "Scope exceeds the reviewed target")

    upstream: dict[str, set[str]] = {}

    def visit(key: str, trail: tuple[str, ...]) -> set[str]:
        if key in trail:
            raise SegmentRegistryError("dependency_cycle", key, " -> ".join((*trail, key)))
        if key not in entries:
            raise SegmentRegistryError("missing_dependency", trail[-1], key)
        if key not in upstream:
            ancestors: set[str] = set()
            for parent in entries[key].dependencies:
                ancestors.add(parent)
                ancestors.update(visit(parent, (*trail, key)))
            upstream[key] = ancestors
        return upstream[key]

    for key in entries:
        visit(key, ())
    for key, entry in entries.items():
        for required in entry.inputs:
            if required not in producers:
                raise SegmentRegistryError("missing_input", key, required)
            provider = producers[required]
            if provider is not None and provider not in upstream[key]:
                raise SegmentRegistryError("invalid_dependency_direction", key, required)


def _digest(data: Any) -> str:
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


class SegmentContextReader:
    """Only trusted host code configures a Workspace and a segment registry."""

    def __init__(self, workspace: Workspace, *, registry: Sequence[SegmentSpec] = REGISTRY):
        self._workspace = workspace
        self._registry = tuple(registry)

    def analyze(self, segment_id: str, spec: BearingSpec) -> SegmentSourceSnapshot:
        contract = next((item for item in self._registry if item.segment_id == segment_id), None)
        snapshot = SegmentSourceSnapshot(
            segment_id=segment_id,
            contract=contract,
            specification_sha256=_digest(spec.model_dump(mode="json")),
            topology_signature=spec.topology_signature,
            roller_count=spec.roller_count,
            registry_sha256=_digest(
                {
                    "segments": [asdict(item) for item in self._registry],
                    "host_review": HOST_REVIEW,
                    "asset_path": ASSET_PATH,
                }
            ),
            compatibility=COMPATIBILITY,
        )
        try:
            validate_segments(self._registry)
            if contract is None:
                raise SourceAnalysisError("unregistered_segment", segment_id)
            if not contract.research_enabled:
                raise SourceAnalysisError("research_disabled", segment_id, path=contract.path)
            if (
                contract.compatibility != COMPATIBILITY
                or spec.schema_version != BEARING_SCHEMA_VERSION
            ):
                raise SourceAnalysisError("incompatible_version", segment_id, path=contract.path)
            result = inspect_selection_contact(self._workspace, contract, spec)
        except SegmentRegistryError as error:
            diagnostic = SegmentDiagnostic(error.code, str(error), symbol=error.segment_id)
        except SourceAnalysisError as error:
            diagnostic = error.diagnostic
        else:
            return replace(
                snapshot,
                sources=result.sources,
                target=result.target,
                builder=result.builder,
                regions=result.regions,
                upstream=result.upstream,
                upstream_sha256=_digest([asdict(item) for item in result.upstream]),
                selections=result.selections,
                pairs=result.pairs,
                couplings=result.couplings,
                consumers=result.consumers,
                consumers_sha256=_digest([asdict(item) for item in result.consumers]),
                runtime_unknowns=result.runtime_unknowns,
                review_notes=result.review_notes,
            )
        return replace(snapshot, diagnostics=(diagnostic,), unresolved=(diagnostic.detail,))

    def is_current(self, snapshot: SegmentSourceSnapshot, spec: BearingSpec) -> bool:
        """Require complete equality against a new read, including source bytes and facts."""
        return not self.check_current(snapshot, spec)

    def check_current(
        self,
        snapshot: SegmentSourceSnapshot,
        spec: BearingSpec,
    ) -> tuple[SegmentDiagnostic, ...]:
        """Return staleness diagnostics using fresh analysis at the Workspace boundary."""
        current = self.analyze(snapshot.segment_id, spec)
        if not current.ready:
            return current.diagnostics
        if snapshot == current:
            return ()
        diagnostics = []
        for field, code in (
            ("specification_sha256", "specification_changed"),
            ("registry_sha256", "registry_changed"),
            ("compatibility", "compatibility_changed"),
            ("sources", "source_changed"),
            ("upstream_sha256", "upstream_changed"),
            ("consumers_sha256", "consumers_changed"),
        ):
            if getattr(snapshot, field) != getattr(current, field):
                diagnostics.append(SegmentDiagnostic(code, field, symbol=snapshot.segment_id))
        return tuple(diagnostics) or (
            SegmentDiagnostic(
                "snapshot_mismatch",
                "Snapshot differs from fresh source facts",
                symbol=snapshot.segment_id,
            ),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rollers", type=int, default=8, choices=range(3, 25), metavar="3–24")
    args = parser.parse_args()
    reader = SegmentContextReader(Workspace(Path(__file__).resolve().parents[4]))
    snapshot = reader.analyze("selection_contact", BearingSpec(roller_count=args.rollers))
    print(json.dumps({**asdict(snapshot), "ready": snapshot.ready}, ensure_ascii=False, indent=2))
    return 0 if snapshot.ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
