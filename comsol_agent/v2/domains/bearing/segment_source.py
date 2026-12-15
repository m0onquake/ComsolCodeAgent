"""AST facts for one reviewed Builder/asset combination.

The review pins authorize a narrow interpretation of loops, COMSOL-generated
selection names, and Builder text substitutions. This never builds model code.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Literal

from comsol_agent.v2.tools.models import WorkspaceToolError
from comsol_agent.v2.tools.workspace import Workspace

from .models import BearingSpec
from .segment_contracts import (
    CodeRegion,
    Consumer,
    ContactPair,
    Coupling,
    GeometryExport,
    SegmentDiagnostic,
    SegmentSpec,
    Selection,
    SourceDigest,
    SourceSpan,
)
from .verified_asset import ASSET_SHA256, reviewed_asset_code

_DOMAIN = "comsol_agent/v2/domains/bearing"
BUILDER_PATH = f"{_DOMAIN}/builder.py"
ASSET_PATH = f"{_DOMAIN}/verified_asset.py"
AUDITOR_PATH = f"{_DOMAIN}/auditors.py"
GEOMETRY_PATH = f"{_DOMAIN}/geometry_contract.py"
RUNTIME_AUDIT_PATH = f"{_DOMAIN}/runtime_audit.py"
REVIEW_VERSION = "selection-contact-source-review/1.0"
HOST_REVIEW = {
    BUILDER_PATH: "861e91c82a57779b243be70b07d237940131b5ce270283d8c6c7ecee30dfbe1f",
    ASSET_PATH: "49a6bfebe8ed4d8819b21c82b32750f6f8f203447ca88401d464a5dcf9394d7a",
    AUDITOR_PATH: "96e14b70a03fab8ccfcfbef0a6daa56a91d499f0d6528b0582295e5a8eaa35df",
    GEOMETRY_PATH: "2b2ce9625799c799c9bcb96aec5998fed52842a0e9b34f11d1d993aab9bc4093",
    RUNTIME_AUDIT_PATH: "b2ab5995c84674196201401f7fbbf96af64a8d1ea309f8ee230871c8d0680359",
}
# For this verified asset, geom1 publishes selresultshow=all on these features.
# These are names by COMSOL convention. Membership is established at runtime.
_GEOMETRY_EXPORTS = (
    ("inner_ring", 40, (2,)),
    ("outer_ring", 57, (2,)),
    ("cage", 139, (2, 3)),
    ("roller_partition_{n}", 132, (2, 3)),
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SourceAnalysisError(ValueError):
    def __init__(
        self,
        code: str,
        detail: str,
        *,
        path: str | None = None,
        symbol: str | None = None,
        line: int | None = None,
    ) -> None:
        self.diagnostic = SegmentDiagnostic(code, detail, path, symbol, line)
        super().__init__(detail)


class _Source:
    def __init__(self, path: str, text: str, layer: Literal["host", "asset"]) -> None:
        self.digest = SourceDigest(path, layer, _sha(text))
        self.lines = text.splitlines(keepends=True)
        try:
            self.tree = ast.parse(text, filename=path)
        except (SyntaxError, RecursionError) as error:
            raise SourceAnalysisError(
                "invalid_python",
                "Registered source could not be parsed",
                path=path,
                line=getattr(error, "lineno", None),
            ) from error

    def region(self, symbol: str, start: int, end: int) -> CodeRegion:
        text = "".join(self.lines[start - 1 : end])
        span = SourceSpan(self.digest.path, self.digest.layer, symbol, start, end, _sha(text))
        return CodeRegion(span, text)

    def at(self, node: ast.expr | ast.stmt, symbol: str) -> SourceSpan:
        return self.region(symbol, node.lineno, node.end_lineno or node.lineno).location

    def function(self, symbol: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
        body = self.tree.body
        owner, sep, method = symbol.partition(".")
        if sep:
            classes = [
                node for node in body if isinstance(node, ast.ClassDef) and node.name == owner
            ]
            body = classes[0].body if len(classes) == 1 else []
        name = method if sep else owner
        matches = [
            node
            for node in body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        ]
        if len(matches) != 1:
            raise SourceAnalysisError(
                "target_symbol_missing",
                "Expected one registered function definition",
                path=self.digest.path,
                symbol=symbol,
            )
        return matches[0]

    def error(self, detail: str, node: ast.expr | ast.stmt | None = None) -> SourceAnalysisError:
        return SourceAnalysisError(
            "unresolved_interface",
            detail,
            path=self.digest.path,
            line=node.lineno if node is not None else None,
        )


def _read(workspace: Workspace, path: str) -> _Source:
    try:
        read = workspace.read(path)
    except WorkspaceToolError as error:
        raise SourceAnalysisError(error.error_class.value, str(error), path=path) from error
    except OSError as error:
        raise SourceAnalysisError("source_read_failed", type(error).__name__, path=path) from error
    return _Source(read.path, read.content, "host")


def _method(node: ast.AST, name: str) -> ast.Call | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == name:
            return node
    return None


def _receiver(call: ast.Call) -> ast.expr:
    assert isinstance(call.func, ast.Attribute)
    return call.func.value


def _name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _calls(nodes: list[ast.stmt], method: str) -> Iterator[ast.Call]:
    for node in nodes:
        if isinstance(node, ast.Expr) and (call := _method(node.value, method)):
            yield call


def _text(expr: ast.expr, names: dict[str, str | int], source: _Source) -> str:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, (str, int)):
        return str(expr.value)
    if isinstance(expr, ast.Name) and expr.id in names:
        return str(names[expr.id])
    if isinstance(expr, ast.JoinedStr):
        parts: list[str] = []
        for part in expr.values:
            if isinstance(part, ast.FormattedValue) and part.conversion == -1:
                if part.format_spec is None and isinstance(part.value, ast.Name):
                    parts.append(_text(part.value, names, source))
                    continue
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                parts.append(part.value)
                continue
            raise source.error("Unreviewed dynamic tag expression", expr)
        return "".join(parts)
    raise source.error("Unresolved tag expression", expr)


def _literal(expr: ast.expr, value: str) -> bool:
    return isinstance(expr, ast.Constant) and expr.value == value


def _geometry(asset: _Source, count: int) -> tuple[GeometryExport, ...]:
    exports = []
    calls = {node.lineno: node for node in ast.walk(asset.tree) if _method(node, "set")}
    for pattern, line, dimensions in _GEOMETRY_EXPORTS:
        call = calls.get(line)
        if not isinstance(call, ast.Call) or not _literal(call.args[0], "selresult"):
            raise asset.error(f"Missing reviewed geometry export: {pattern}")
        indices = range(1, count + 1) if "{n}" in pattern else (1,)
        for index in indices:
            entity = pattern.format(n=index)
            for dimension in dimensions:
                suffix = "dom" if dimension == 3 else "bnd"
                exports.append(
                    GeometryExport(
                        f"geom1_{entity}_{suffix}",
                        entity,
                        dimension,
                        asset.at(call, pattern),
                    )
                )
    return tuple(exports)


def _selection_calls(
    nodes: list[ast.stmt],
    names: dict[str, str | int],
    groups: dict[str, list[str]],
    selections: dict[str, Selection],
    asset: _Source,
) -> None:
    for call in _calls(nodes, "create"):
        namespace = _method(_receiver(call), "selection")
        if namespace is None or not _name(_receiver(namespace), "comp"):
            continue
        tag, kind = (_text(arg, names, asset) for arg in call.args)
        if tag in selections:
            raise asset.error(f"Duplicate selection {tag}", call)
        origin = asset.at(call, tag)
        selections[tag] = Selection(tag, kind, 0, (), origin, None, origin)
    for call in _calls(nodes, "set"):
        namespace = _method(_receiver(call), "selection")
        if namespace is None or not _name(_receiver(namespace), "comp"):
            continue
        key, value = call.args
        if not (_literal(key, "entitydim") or _literal(key, "input")):
            continue
        tag = _text(namespace.args[0], names, asset)
        if tag not in selections:
            raise asset.error(f"Undefined selection {tag}", call)
        original = selections[tag]
        if _literal(key, "entitydim"):
            dim = _text(value, names, asset)
            if dim not in {"2", "3"}:
                raise asset.error(f"Invalid entity dimension for {tag}", call)
            selections[tag] = replace(
                original,
                dimension=int(dim),
                dimension_origin=asset.at(call, tag),
            )
        else:
            if isinstance(value, ast.Name) and value.id in groups:
                inputs = tuple(groups[value.id])
            elif isinstance(value, ast.List):
                inputs = tuple(_text(item, names, asset) for item in value.elts)
            else:
                raise asset.error(f"Unresolved inputs for {tag}", call)
            selections[tag] = replace(original, inputs=inputs, input_origin=asset.at(call, tag))


def _selections(
    asset: _Source,
    count: int,
    builder: _Source,
    upstream: tuple[GeometryExport, ...],
) -> tuple[tuple[Selection, ...], tuple[Coupling, ...]]:
    nodes = asset.tree.body
    items: dict[str, Selection] = {}
    couplings: list[Coupling] = []
    groups: dict[str, list[str]] = {}
    _selection_calls([node for node in nodes if 163 <= node.lineno < 245], {}, groups, items, asset)
    loop = next(node for node in nodes if node.lineno == 245)
    if not isinstance(loop, ast.For):
        raise asset.error("Reviewed roller selection loop missing")
    for n in range(1, count + 1):
        names: dict[str, str | int] = {"n": n}
        for node in loop.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.JoinedStr):
                target = node.targets[0]
                if isinstance(target, ast.Name) and target.id.endswith("_tag"):
                    names[target.id] = _text(node.value, names, asset)
        _selection_calls(loop.body, names, groups, items, asset)
        couplings.extend(_couplings(loop.body, names, asset))
        for append in _calls(loop.body, "append"):
            owner = _receiver(append)
            if isinstance(owner, ast.Name):
                groups.setdefault(owner.id, []).append(_text(append.args[0], names, asset))
    _selection_calls(
        [node for node in nodes if 315 <= node.lineno <= 326],
        {},
        groups,
        items,
        asset,
    )
    couplings.extend(_couplings([node for node in nodes if 328 <= node.lineno <= 330], {}, asset))

    # Read the actual overlay targets from the pinned Builder, and report its
    # interface effects without constructing or executing the replacement text.
    symbol = "_complete_cylindrical_boundary_selections"
    function = builder.function(symbol)
    overlay = next(node for node in function.body if isinstance(node, ast.For))
    if not isinstance(overlay.iter, ast.Tuple):
        raise builder.error("Missing reviewed circumference overlay", overlay)
    location = builder.at(overlay, symbol)
    for row in overlay.iter.elts:
        if not isinstance(row, ast.Tuple):
            raise builder.error("Invalid circumference overlay", overlay)
        box, _, target, boundary = (_text(item, {}, builder) for item in row.elts)
        mirror, union = f"{box}_negative_x", f"{box}_circumference"
        items[mirror] = Selection(mirror, "Box", 2, (), location, None, location)
        items[union] = Selection(union, "Union", 2, (box, mirror), location, location, location)
        items[target] = replace(items[target], inputs=(union, boundary), input_origin=location)
    dimensions = {export.tag: export.dimension for export in upstream}
    dimensions.update({selection.tag: selection.dimension for selection in items.values()})
    for selection in items.values():
        if selection.dimension not in (2, 3) or any(
            dimensions.get(tag) != selection.dimension for tag in selection.inputs
        ):
            raise asset.error(f"Missing or dimensionally incompatible input for {selection.tag}")
        if selection.kind != "Box" and not selection.inputs:
            raise asset.error(f"Missing inputs for {selection.tag}")
    if any(item.selection not in dimensions for item in couplings):
        raise asset.error("Coupling references an unknown selection")
    return tuple(items.values()), tuple(couplings)


def _couplings(
    nodes: list[ast.stmt],
    names: dict[str, str | int],
    asset: _Source,
) -> Iterator[Coupling]:
    bindings = {}
    for call in _calls(nodes, "named"):
        selection = _method(_receiver(call), "selection")
        if selection and (coupling := _method(_receiver(selection), "cpl")):
            tag = _text(coupling.args[0], names, asset)
            bindings[tag] = (_text(call.args[0], names, asset), asset.at(call, tag))
    for call in _calls(nodes, "create"):
        if _method(_receiver(call), "cpl"):
            tag, kind = (_text(arg, names, asset) for arg in call.args)
            if tag not in bindings:
                raise asset.error(f"Missing selection for coupling {tag}", call)
            selection_tag, location = bindings[tag]
            yield Coupling(tag, kind, selection_tag, asset.at(call, tag), location)


def _pairs(asset: _Source, selections: tuple[Selection, ...]) -> tuple[ContactPair, ...]:
    physics_setup = next(node for node in asset.tree.body if node.lineno == 160)
    if not isinstance(physics_setup, ast.Expr) or not isinstance(physics_setup.value, ast.Call):
        raise asset.error("No reviewed Solid Mechanics interface")
    physics = _text(physics_setup.value.args[0], {}, asset)
    physics_origin = asset.at(physics_setup, physics)
    boundaries = {item.tag for item in selections if item.dimension == 2}
    pair_nodes = [node for node in asset.tree.body if 332 <= node.lineno <= 341]
    contact_nodes = [node for node in asset.tree.body if 377 <= node.lineno <= 386]
    manual = {}
    for call in _calls(pair_nodes, "manualSelection"):
        namespace = _method(_receiver(call), "pair")
        if namespace and isinstance(call.args[0], ast.Constant) and call.args[0].value is True:
            tag = _text(namespace.args[0], {}, asset)
            manual[tag] = asset.at(call, tag)
    endpoints: dict[tuple[str, str], tuple[str, SourceSpan]] = {}
    for call in _calls(pair_nodes, "named"):
        endpoint = _receiver(call)
        for side in ("source", "destination"):
            if (method := _method(endpoint, side)) and (pair := _method(_receiver(method), "pair")):
                tag = _text(pair.args[0], {}, asset)
                endpoints[tag, side] = (_text(call.args[0], {}, asset), asset.at(call, side))
    features: dict[str, tuple[str, SourceSpan]] = {}
    for node in contact_nodes:
        if isinstance(node, ast.Assign) and (create := _method(node.value, "create")):
            var = node.targets[0]
            if isinstance(var, ast.Name) and _literal(create.args[1], "Contact"):
                feature = _text(create.args[0], {}, asset)
                features[var.id] = (feature, asset.at(node, feature))
    bindings: dict[str, tuple[str, SourceSpan, SourceSpan]] = {}
    for call in _calls(contact_nodes, "set"):
        owner = _receiver(call)
        if _literal(call.args[0], "pairs") and isinstance(owner, ast.Name):
            tags = call.args[1]
            if not isinstance(tags, ast.List) or len(tags.elts) != 1 or owner.id not in features:
                raise asset.error("Unresolved physics pair binding", call)
            tag = _text(tags.elts[0], {}, asset)
            feature, origin = features[owner.id]
            bindings[tag] = feature, asset.at(call, feature), origin
    pairs = []
    for call in _calls(pair_nodes, "create"):
        tag = _text(call.args[0], {}, asset)
        src = endpoints.get((tag, "source"))
        dst = endpoints.get((tag, "destination"))
        binding = bindings.get(tag)
        if not src or not dst or not binding or tag not in manual or {src[0], dst[0]} - boundaries:
            raise asset.error(f"Incomplete pair interface: {tag}", call)
        pairs.append(
            ContactPair(
                tag,
                src[0],
                dst[0],
                physics,
                binding[0],
                asset.at(call, tag),
                src[1],
                dst[1],
                physics_origin,
                binding[1],
                binding[2],
                manual[tag],
            )
        )
    return tuple(pairs)


def _asset_consumers(
    asset: _Source,
    count: int,
    pairs: tuple[ContactPair, ...],
    available: set[str],
    coupling_tags: set[str],
) -> tuple[Consumer, ...]:
    consumers = [Consumer(pair.tag, "contact", pair.feature, pair.binding_origin) for pair in pairs]
    for node in asset.tree.body:
        if not 343 <= node.lineno <= 465:
            continue
        if isinstance(node, ast.For):
            # The pinned Builder specializes both the physics and probe loop bounds.
            bodies = [(node.body, {"n": n}) for n in range(1, count + 1)]
        else:
            bodies = [([node], {})]
        for body, names in bodies:
            for call in _calls(body, "named"):
                if not (343 <= call.lineno <= 375 or 388 <= call.lineno <= 428):
                    # The pinned Builder removes redundant Contact.selection edits.
                    continue
                tag = _text(call.args[0], names, asset)
                binding = _method(_receiver(call), "selection")
                if tag not in available or binding is None:
                    raise asset.error(f"Unresolved downstream selection {tag}", call)
                interface = ast.unparse(_receiver(binding))
                kind = "physics" if call.lineno <= 375 else "mesh"
                consumers.append(Consumer(tag, kind, interface, asset.at(call, interface)))
            for call in _calls(body, "set"):
                if call.lineno < 441 or not _literal(call.args[0], "expr"):
                    continue
                expr = _text(call.args[1], names, asset)
                if expr.startswith("maxop_"):
                    tag = expr.partition("(")[0]
                    if tag not in coupling_tags:
                        raise asset.error(f"Unresolved postprocessing coupling {tag}", call)
                    consumers.append(Consumer(tag, "postprocessing", expr, asset.at(call, expr)))
    return tuple(consumers)


def _audit_consumers(
    sources: dict[str, _Source],
    count: int,
    available: set[str],
) -> tuple[Consumer, ...]:
    scopes = {
        AUDITOR_PATH: ("BearingSelectionAuditor.audit", "BearingContactAuditor.audit"),
        RUNTIME_AUDIT_PATH: ("ReviewedStrictAuditCollector._engineering_preview",),
        GEOMETRY_PATH: ("audit_built_geometry",),
    }
    consumers = []
    for path, symbols in scopes.items():
        source = sources[path]
        for symbol in symbols:
            function = source.function(symbol)
            for node in ast.walk(function):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    tags = (node.value,)
                elif (
                    isinstance(node, ast.JoinedStr)
                    and node.values
                    and isinstance(first := node.values[0], ast.Constant)
                    and isinstance(first.value, str)
                    and first.value.startswith("sel_")
                ):
                    tags = tuple(_text(node, {"index": n}, source) for n in range(1, count + 1))
                else:
                    continue
                for tag in tags:
                    # Only registered selection/pair/geometry tokens are interfaces.
                    if tag in available:
                        consumers.append(Consumer(tag, "audit", symbol, source.at(node, symbol)))
    return tuple(sorted(consumers, key=lambda x: (x.location.path, x.location.start_line, x.tag)))


@dataclass(frozen=True, slots=True)
class _Inspection:
    sources: tuple[SourceDigest, ...]
    target: SourceSpan
    builder: SourceSpan
    regions: tuple[CodeRegion, ...]
    upstream: tuple[GeometryExport, ...]
    selections: tuple[Selection, ...]
    pairs: tuple[ContactPair, ...]
    couplings: tuple[Coupling, ...]
    consumers: tuple[Consumer, ...]
    runtime_unknowns: tuple[str, ...]
    review_notes: tuple[str, ...]


def inspect_selection_contact(
    workspace: Workspace,
    contract: SegmentSpec,
    spec: BearingSpec,
) -> _Inspection:
    builder = _read(workspace, contract.path)
    symbols = (*contract.symbols, "deterministic_model_code", "_specialize_reviewed_topology")
    functions = {symbol: builder.at(builder.function(symbol), symbol) for symbol in symbols}
    sources = {BUILDER_PATH: builder}
    for path, digest in HOST_REVIEW.items():
        source = builder if path == BUILDER_PATH else _read(workspace, path)
        if source.digest.sha256 != digest:
            raise SourceAnalysisError(
                "source_review_mismatch",
                f"No {REVIEW_VERSION} export definition for SHA-256 {source.digest.sha256}",
                path=path,
            )
        sources[path] = source
    # Use the installed, trusted decoder only after the actual workspace wrapper
    # passes the review hash; never import the workspace file or parse its payload by executing it.
    try:
        code = reviewed_asset_code()
    except (RuntimeError, ValueError) as error:
        raise SourceAnalysisError("asset_integrity", str(error), path=ASSET_PATH) from error
    if _sha(code) != ASSET_SHA256:
        raise SourceAnalysisError(
            "asset_integrity",
            "Decoded asset digest mismatch",
            path=ASSET_PATH,
        )
    if spec.roller_length_mm / 2 <= 0.6:
        raise SourceAnalysisError(
            "incompatible_specification",
            "Roller contact selection has no positive axial span",
            path=BUILDER_PATH,
            symbol="_specialize_reviewed_selection_boxes",
        )
    asset = _Source(ASSET_PATH, code, "asset")
    upstream = _geometry(asset, spec.roller_count)
    selections, couplings = _selections(asset, spec.roller_count, builder, upstream)
    pairs = _pairs(asset, selections)
    available = {item.tag for item in (*upstream, *selections, *pairs)}
    consumers = (
        *_asset_consumers(asset, spec.roller_count, pairs, available, {c.tag for c in couplings}),
        *_audit_consumers(sources, spec.roller_count, available),
    )
    regions = tuple(
        builder.region(symbol, functions[symbol].start_line, functions[symbol].end_line)
        for symbol in contract.symbols
    )
    return _Inspection(
        sources=tuple(source.digest for source in (*sources.values(), asset)),
        target=functions[contract.symbols[0]],
        builder=functions["deterministic_model_code"],
        regions=(
            *regions,
            asset.region("named_selections_and_pairs", 163, 341),
            asset.region("contact_features_before_builder_substitutions", 377, 386),
        ),
        upstream=upstream,
        selections=selections,
        pairs=pairs,
        couplings=couplings,
        consumers=consumers,
        runtime_unknowns=(
            "COMSOL entity IDs, counts, areas and cylindrical coverage.",
            "Resolved contact endpoint memberships, gaps, orientation and physics behavior.",
            "Mesh size/quality and actual target solution or physical audit result.",
        ),
        review_notes=(
            "Asset lines are before Builder substitutions. Host lines use the workspace file.",
            "Geometry comes from comp1/geom1 assembly with automatic pairs disabled.",
            "Builder specializes roller loop bounds and box coordinates from BearingSpec.",
            "Builder adds mirrored boxes and circumference unions for the raceways and support.",
            "Builder removes redundant Contact.selection edits; pairs remain manually bound.",
        ),
    )
