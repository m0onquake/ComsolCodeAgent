"""Immutable contracts for the bearing segment source reader."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class SegmentSpec:
    segment_id: str
    responsibility: str
    version: str
    path: str
    symbols: tuple[str, ...]
    dependencies: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    editable_symbols: tuple[str, ...]
    protected: tuple[str, ...]
    validators: tuple[str, ...]
    provenance: str
    compatibility: tuple[str, ...]
    research_enabled: bool = False


@dataclass(frozen=True, slots=True)
class SourceSpan:
    path: str
    layer: Literal["host", "asset"]
    symbol: str
    start_line: int
    end_line: int
    sha256: str


@dataclass(frozen=True, slots=True)
class SourceDigest:
    path: str
    layer: Literal["host", "asset"]
    sha256: str


@dataclass(frozen=True, slots=True)
class CodeRegion:
    location: SourceSpan
    text: str


@dataclass(frozen=True, slots=True)
class GeometryExport:
    tag: str
    entity: str
    dimension: int
    origin: SourceSpan


@dataclass(frozen=True, slots=True)
class Selection:
    tag: str
    kind: str
    dimension: int
    inputs: tuple[str, ...]
    origin: SourceSpan
    input_origin: SourceSpan | None
    dimension_origin: SourceSpan


@dataclass(frozen=True, slots=True)
class ContactPair:
    tag: str
    source: str
    destination: str
    physics: str
    feature: str
    origin: SourceSpan
    source_origin: SourceSpan
    destination_origin: SourceSpan
    physics_origin: SourceSpan
    binding_origin: SourceSpan
    feature_origin: SourceSpan
    manual_selection_origin: SourceSpan


@dataclass(frozen=True, slots=True)
class Coupling:
    tag: str
    kind: str
    selection: str
    origin: SourceSpan
    selection_origin: SourceSpan


@dataclass(frozen=True, slots=True)
class Consumer:
    tag: str
    consumer: Literal["physics", "mesh", "postprocessing", "audit", "contact"]
    interface: str
    location: SourceSpan


@dataclass(frozen=True, slots=True)
class SegmentDiagnostic:
    code: str
    detail: str
    path: str | None = None
    symbol: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class SegmentSourceSnapshot:
    segment_id: str
    contract: SegmentSpec | None
    specification_sha256: str
    topology_signature: str
    roller_count: int
    registry_sha256: str
    compatibility: tuple[str, ...]
    sources: tuple[SourceDigest, ...] = ()
    target: SourceSpan | None = None
    builder: SourceSpan | None = None
    regions: tuple[CodeRegion, ...] = ()
    upstream: tuple[GeometryExport, ...] = ()
    upstream_sha256: str = ""
    selections: tuple[Selection, ...] = ()
    pairs: tuple[ContactPair, ...] = ()
    couplings: tuple[Coupling, ...] = ()
    consumers: tuple[Consumer, ...] = ()
    consumers_sha256: str = ""
    unresolved: tuple[str, ...] = ()
    runtime_unknowns: tuple[str, ...] = ()
    review_notes: tuple[str, ...] = ()
    diagnostics: tuple[SegmentDiagnostic, ...] = ()

    @property
    def ready(self) -> bool:
        return self.target is not None and not self.diagnostics and not self.unresolved

    @property
    def current_code(self) -> str:
        return "\n".join(region.text for region in self.regions)

    @property
    def protected(self) -> tuple[str, ...]:
        return self.contract.protected if self.contract else ()
