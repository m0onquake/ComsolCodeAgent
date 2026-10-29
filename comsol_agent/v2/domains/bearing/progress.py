"""Minimum trust evidence for intermediate bearing continuation checkpoints."""

from __future__ import annotations

import math
from typing import Any

from comsol_agent.v2.runtime.comsol.artifacts import canonical_sha256

from .models import BearingSpec
from .results import evaluate_target_results


def capture_progress_baseline(handle: Any, spec: BearingSpec) -> dict[str, Any]:
    """Read protected model state; all solver and initialization nodes are excluded.

    MPh's typed property reader includes geometry feature inputs and material
    property groups. An unreadable protected property fails closed.
    """
    model = handle.mph_model
    component = model.java.component("comp1")
    pairs = {}
    for tag in sorted(str(value) for value in component.pair().tags()):
        pair = component.pair(tag)
        pairs[tag] = {
            "source_named": str(pair.source().named()),
            "source": [int(value) for value in pair.source().entities()],
            "destination_named": str(pair.destination().named()),
            "destination": [int(value) for value in pair.destination().entities()],
        }
    solid = component.physics("solid")
    contact_bindings = {
        tag: [str(value) for value in solid.feature(tag).getStringArray("pairs")]
        for tag in ("contact_all_rollers_inner", "contact_all_rollers_outer")
    }
    material_assignments = {
        str(tag): [int(value) for value in component.material(str(tag)).selection().entities()]
        for tag in component.material().tags()
    }
    state = {
        "specification": spec.model_dump(mode="json", exclude={"provenance"}),
        "parameters": {
            str(name): str(value)
            for name, value in model.parameters().items()
            if name
            not in {
                "radial_load",
                "inner_radial_displacement",
                "mesh_bulk_size",
                "mesh_contact_size",
            }
        },
        "geometry": _node_state(model / "geometries"),
        "materials": _node_state(model / "materials"),
        "material_assignments": material_assignments,
        "pairs": pairs,
        "contact_bindings": contact_bindings,
        "load_expression": [
            str(value) for value in solid.feature("load_inner_bore").getStringArray("FperArea")
        ],
    }
    return {"protected_state_sha256": canonical_sha256(state), "protected_state": state}


def verify_progress(
    handle: Any, spec: BearingSpec, *, point_n: float, baseline: dict[str, Any]
) -> dict[str, Any]:
    current = capture_progress_baseline(handle, spec)
    before = baseline.get("protected_state_sha256")
    unchanged = bool(before and current["protected_state_sha256"] == before)
    if not unchanged:
        raise RuntimeError("protected bearing inputs changed during continuation or repair")
    java = handle.mph_model.java
    datasets = [str(value) for value in java.result().dataset().tags()]
    if not datasets:
        raise RuntimeError("progress verification requires a concrete solution dataset")
    # The deterministic continuation uses std1/sol1. Use only a Solution dataset
    # explicitly bound to that solver, never a plot level or interpolation set.
    candidates = [
        tag
        for tag in datasets
        if str(java.result().dataset(tag).getType()) == "Solution"
        and str(java.result().dataset(tag).getString("solution")) == "sol1"
    ]
    if not candidates:
        raise RuntimeError("no Solution dataset is bound to continuation solver sol1")
    evidence = evaluate_target_results(java, dataset=candidates[-1], target_load_n=point_n)
    stress = float(evidence["stress"]["value"])
    displacement = float(evidence["displacement"]["value"])
    return {
        "observed_load_point_n": evidence["selected_parameter_value_n"],
        "actual_load_point_matches": math.isclose(
            evidence["selected_parameter_value_n"],
            point_n,
            rel_tol=1e-9,
            abs_tol=1e-12,
        ),
        "stress_value": stress,
        "displacement_value": displacement,
        "finite_stress": math.isfinite(stress),
        "finite_displacement": math.isfinite(displacement),
        "protected_inputs_unchanged": unchanged,
        "protected_state_sha256": before,
        "result_evidence": evidence,
        "verifier": "bearing.progress-trust@1.0.0",
        "promotion_eligible": False,
    }


def _node_state(node: Any) -> dict[str, Any]:
    return {
        "tag": node.tag(),
        "properties": _json_value(node.properties()),
        "children": [_node_state(child) for child in node.children()],
    }


def _json_value(value: Any) -> Any:
    if hasattr(value, "tolist"):
        return _json_value(value.tolist())
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if value is None:
        return None
    # JPype scalar subclasses satisfy isinstance(..., int/float), but their
    # native wrappers cannot cross the spawn worker's pickle boundary.
    for scalar_type in (bool, int, float, str):
        if isinstance(value, scalar_type):
            return scalar_type(value)
    return str(value)
