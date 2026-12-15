"""M7 contracts, deterministic paths, builders, auditors and extensions."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from comsol_agent.v2.domains.bearing import (
    BearingContactAuditor,
    BearingEngineeringPreviewAuditor,
    BearingGeometryAuditor,
    BearingPhysicalAuditor,
    BearingSelectionAuditor,
    BearingSpec,
    ChangeRoute,
    ContinuationProfile,
    DynamicLoadContinuation,
    LoadDirection,
    ParameterOverridePath,
    bearing_extensions,
    classify_changes,
)
from comsol_agent.v2.domains.bearing.builder import build_plan, deterministic_model_code
from comsol_agent.v2.domains.bearing.continuation import build_continuation
from comsol_agent.v2.domains.bearing.geometry_contract import (
    BuiltGeometryContractError,
    assess_cage_axial_layout,
    audit_built_geometry,
)
from comsol_agent.v2.domains.bearing.results import evaluate_target_results
from comsol_agent.v2.domains.bearing.solver import (
    apply_solver_relative_tolerance,
    bind_progress_initial_solution,
)
from comsol_agent.v2.domains.bearing.verified_asset import ASSET_SHA256, reviewed_asset_code
from comsol_agent.v2.extensions import (
    CompatibilityPolicy,
    ExtensionKind,
    ExtensionLoader,
    ExtensionRegistry,
    PermissionPolicy,
    PermissionSet,
    ResolutionContext,
)


def variant(**changes: object) -> BearingSpec:
    values = BearingSpec().model_dump(exclude={"topology_signature", "build_signature"})
    values.update(changes)
    if {"pitch_radius_mm", "roller_diameter_mm", "radial_clearance_mm"} & changes.keys():
        pitch = float(values["pitch_radius_mm"])
        radius = float(values["roller_diameter_mm"]) / 2
        clearance = float(values["radial_clearance_mm"]) / 2
        if "inner_race_outer_radius_mm" not in changes:
            values["inner_race_outer_radius_mm"] = pitch - radius - clearance
        if "outer_race_inner_radius_mm" not in changes:
            values["outer_race_inner_radius_mm"] = pitch + radius + clearance
    return BearingSpec.model_validate(values)


def spec_input(spec: BearingSpec) -> dict[str, object]:
    return spec.model_dump(exclude={"topology_signature", "build_signature"})


def result_evidence(spec: BearingSpec) -> dict[str, object]:
    dataset = "dset7"
    solution_number = 2
    stress = {
        "success": True,
        "value": 4.5e4,
        "expression": "solid.mises/1[Pa]",
        "base_expression": "solid.mises",
        "unit": "Pa",
        "dataset": dataset,
        "solution_number": solution_number,
        "node_tag": "v2_target_max_mises",
        "node_kind": "MaxVolume",
        "source": "java:MaxVolume.getReal",
        "solution_bindings": [{"property": "solnum", "value": "2"}],
    }
    return {
        "success": True,
        "dataset": dataset,
        "parameter_name": "radial_load",
        "parameter_expression": "radial_load/1[N]",
        "parameter_unit": "N",
        "selected_parameter_value_n": spec.target_radial_load_n,
        "solution_number": solution_number,
        "stress": stress,
        "displacement": {
            **stress,
            "value": 1e-7,
            "expression": "solid.disp/1[m]",
            "base_expression": "solid.disp",
            "unit": "m",
            "node_tag": "v2_target_max_displacement",
        },
    }


def test_bearing_spec_is_strict_versioned_and_rejects_impossible_geometry() -> None:
    schema = BearingSpec.model_json_schema()
    assert schema["additionalProperties"] is False
    assert BearingSpec().domain == "bearing"
    with pytest.raises(ValidationError, match="inner race radius"):
        BearingSpec(inner_race_outer_radius_mm=26)
    with pytest.raises(ValidationError, match="overlap"):
        BearingSpec(roller_count=24, cage_pocket_clearance_mm=2)
    with pytest.raises(ValidationError, match="CAGE_END_RING_DISCONNECTED"):
        BearingSpec(bearing_width_mm=16.5, roller_length_mm=16)


def test_cage_axial_policy_reports_confirmable_changes_for_impossible_request() -> None:
    assessment = assess_cage_axial_layout(
        bearing_width_mm=15,
        roller_length_mm=15,
        cage_to_ring_axial_clearance_mm=0.25,
        cage_pocket_axial_clearance_mm=0.2,
    )
    assert assessment.passed is False
    assert assessment.issues[0].code == "CAGE_END_RING_DISCONNECTED"
    assert assessment.issues[0].requires_user_confirmation is True
    assert "是否确认修改后重新建模" in assessment.confirmation_questions()[0]


def test_schema_1_0_spec_migrates_to_versioned_axial_defaults() -> None:
    old = BearingSpec().model_dump(
        mode="json", exclude={"topology_signature", "build_signature"}
    )
    old["schema_version"] = "1.0"
    old.pop("cage_to_ring_axial_clearance_mm")
    old.pop("cage_pocket_axial_clearance_mm")

    migrated = BearingSpec.model_validate(old)

    assert migrated.schema_version == "1.1"
    assert migrated.cage_width_mm == pytest.approx(17.5)
    assert migrated.cage_pocket_length_mm == pytest.approx(16.4)
    assert migrated.provenance["schema_migration"].startswith("1.0->1.1")


@pytest.mark.parametrize(
    ("changes", "route"),
    [
        ({"target_radial_load_n": 101.0}, ChangeRoute.PARAMETER_OVERRIDE),
        ({"roller_phase_deg": 15.0}, ChangeRoute.DETERMINISTIC_REBUILD),
        ({"load_direction": LoadDirection.NEGATIVE_Y}, ChangeRoute.PARAMETER_OVERRIDE),
        ({"mesh_contact_size_mm": 1.8}, ChangeRoute.PARAMETER_OVERRIDE),
        ({"roller_count": 10}, ChangeRoute.DETERMINISTIC_REBUILD),
    ],
)
def test_supported_changes_never_route_to_full_llm(
    changes: dict[str, object], route: ChangeRoute
) -> None:
    change_set = classify_changes(BearingSpec(), variant(**changes))
    assert change_set.route == route
    assert change_set.topology_unchanged
    assert change_set.requires_llm is False


def test_geometry_change_is_typed_parameter_override() -> None:
    changed = variant(
        inner_diameter_mm=42,
        outer_diameter_mm=82,
        bearing_width_mm=20,
        roller_length_mm=18,
    )
    plan = ParameterOverridePath().plan(BearingSpec(), changed)
    assert plan["route"] == "deterministic_rebuild"
    assert plan["parameter_patch"]["inner_diameter"] == "42[mm]"
    assert plan["parameter_patch"]["roller_length"] == "18[mm]"
    assert plan["llm_calls"] == 0
    assert plan["restore_checkpoint"] is None


def test_roller_count_uses_deterministic_rebuild_not_parameter_patch_or_llm() -> None:
    plan = ParameterOverridePath().plan(BearingSpec(), variant(roller_count=10))
    assert plan["route"] == "deterministic_rebuild"
    assert plan["requires_builder"] is True
    assert plan["llm_calls"] == 0


def test_solver_tolerance_plan_is_not_an_empty_parameter_override() -> None:
    changed = variant(solver_relative_tolerance=0.01)
    plan = ParameterOverridePath().plan(BearingSpec(), changed)
    assert plan["route"] == "parameter_override"
    assert plan["parameter_patch"] == {}
    assert plan["solver_patch"] == {"stationary.stol": 0.01}


def test_builder_has_exact_a_d_plan_and_specializes_reviewed_asset() -> None:
    spec = BearingSpec(
        roller_count=10,
        inner_diameter_mm=45,
        outer_diameter_mm=90,
        bearing_width_mm=20,
        roller_diameter_mm=7.5,
        roller_length_mm=17,
        pitch_radius_mm=34,
        inner_race_outer_radius_mm=29.5,
        outer_race_inner_radius_mm=38.5,
        cage_inner_radius_mm=29.8,
        cage_outer_radius_mm=38.2,
        cage_pocket_clearance_mm=0.3,
        radial_clearance_mm=1.5,
        roller_phase_deg=7.5,
        target_radial_load_n=1.0,
    )
    plan = build_plan(spec)
    assert [stage.stage[0] for stage in plan.stages] == ["A", "B", "C", "D"]
    assert plan.llm_calls == 0
    code = deterministic_model_code(spec)
    assert "contact_all_rollers_inner.selection().named" not in code
    assert "contact_all_rollers_outer.selection().named" not in code
    assert ".set('data', 'dset1')" not in code
    assert "model.param().set('roller_count', '10')" in code
    assert "for i in range(roller_count)" in code
    assert "model.param().set('roller_angular_offset_deg', '7.5[deg]')" in code
    assert "model.param().set('radial_load', '1[N]')" in code
    assert "model.param().set('cage_width', '19.5[mm]')" in code
    assert "model.param().set('cage_pocket_length', '17.4[mm]')" in code
    assert "feature('fin').set('createpairs', False)" in code
    assert "feature('fin').set('createpairs', True)" not in code
    assert "feature(pocket_tag).set('h', 'cage_pocket_length')" in code
    assert "feature(pocket_tag).set('pos', pocket_pos_str)" in code


def test_bundled_reviewed_asset_is_content_addressed() -> None:
    raw = reviewed_asset_code().encode("utf-8")
    assert hashlib.sha256(raw).hexdigest() == ASSET_SHA256


def test_builder_specializes_reviewed_strict_asset_for_roller_count_and_geometry() -> None:
    spec = variant(
        roller_count=12,
        pitch_radius_mm=35,
        roller_diameter_mm=8,
        roller_length_mm=16,
        cage_inner_radius_mm=31.2,
        cage_outer_radius_mm=38.8,
        roller_phase_deg=15,
    )
    code = deterministic_model_code(spec)
    assert "model.param().set('roller_count', '12')" in code
    assert "num_rollers = 12" in code
    assert "roller_count = 12" in code
    assert "for i in range(12):" in code
    assert code.count("pitch_radius_mm = 35") == 2
    assert code.count("roller_diameter_mm = 8") == 2
    assert code.count("roller_length_mm = 16") == 2
    assert code.count("offset_deg = 15") == 2
    assert "comp.selection('box_inner_raceway').set('xmin', '30.9[mm]')" in code
    assert "comp.selection('box_inner_raceway').set('xmax', '31.1[mm]')" in code
    assert "comp.selection('box_outer_raceway').set('xmin', '38.9[mm]')" in code
    assert "comp.selection('box_outer_raceway').set('xmax', '39.1[mm]')" in code
    assert "comp.selection('box_outer_support').set('xmin', '39.9[mm]')" in code
    assert "comp.selection('box_outer_support').set('xmax', '40.1[mm]')" in code
    assert "comp.selection('box_inner_bore').set('xmin', '-20.1[mm]')" in code
    assert "comp.selection('box_inner_bore').set('zmax', '9.1[mm]')" in code
    assert "comp.selection(box_inner_tag).set('zmin', '-7.4[mm]')" in code
    assert "comp.selection(box_outer_tag).set('zmax', '7.4[mm]')" in code
    for stale in ("29.4[mm]", "29.6[mm]", "38.4[mm]", "38.6[mm]", "44.9[mm]", "45.1[mm]"):
        assert stale not in code
    assert "sel_all_roller_boundaries" in code
    assert "cp_all_rollers_inner" in code
    assert "contact_all_rollers_inner" in code
    assert "sel_roller_{n}_boundary" in code
    assert "intop_roller_{n}" in code


@pytest.mark.parametrize(
    ("bearing_width", "roller_length", "expected_cage", "expected_pocket"),
    [
        (15.0, 13.0, "14.5[mm]", "13.4[mm]"),
        (18.0, 16.0, "17.5[mm]", "16.4[mm]"),
        (20.0, 16.0, "19.5[mm]", "16.4[mm]"),
    ],
)
def test_builder_keeps_cage_inside_and_connected_across_sizes(
    bearing_width: float,
    roller_length: float,
    expected_cage: str,
    expected_pocket: str,
) -> None:
    spec = variant(
        bearing_width_mm=bearing_width,
        roller_length_mm=roller_length,
    )
    code = deterministic_model_code(spec)
    assert f"model.param().set('cage_width', '{expected_cage}')" in code
    assert f"model.param().set('cage_pocket_length', '{expected_pocket}')" in code
    assert "feature('fin').set('createpairs', False)" in code


class _GeometryFakeEntities:
    def __init__(self, count: int):
        self.count = count

    def entities(self, dimension: int | None = None) -> list[int]:
        return list(range(self.count))


class _GeometryFakeTags:
    def __init__(self, tags: tuple[str, ...]):
        self._tags = tags

    def tags(self) -> tuple[str, ...]:
        return self._tags


class _GeometryFakePhysics:
    def __init__(self, tags: tuple[str, ...], *, automatic_bound: bool = False):
        self._features = _GeometryFakeTags(tags)
        self._automatic_bound = automatic_bound

    def feature(self, tag: str | None = None):
        if tag is None:
            return self._features
        assert tag == "dcnt1"
        return _GeometryFakeContactFeature(self._automatic_bound)


class _GeometryFakeContactFeature:
    def __init__(self, bound: bool):
        self.bound = bound

    def selection(self) -> _GeometryFakeEntities:
        return _GeometryFakeEntities(2 if self.bound else 0)

    def getString(self, name: str) -> str:  # noqa: N802 - mirrors COMSOL Java API
        assert name == "pairs"
        return "ap1" if self.bound else "[]"


class _GeometryFakeMeasure:
    def __init__(self, *, half: bool = False):
        self.half = half
        self.radius = 0.0
        self.area_scale = 1.0

    def selection(self):
        return self

    def geom(self, dimension):
        assert dimension == 2

    def set(self, entities):
        self.radius = entities[-1]

    def getArea(self):  # noqa: N802 - COMSOL API
        import math
        return (
            (1 if self.half else 2) * math.pi * self.radius
            * BearingSpec().bearing_width_mm * self.area_scale
        )

    def getBoundingBox(self):  # noqa: N802 - COMSOL API
        r = self.radius
        h = BearingSpec().bearing_width_mm / 2
        return [0 if self.half else -r, r, -r, r, -h, h]


class _GeometryFakeComponent:
    def __init__(self, roller_count: int, *, cage_domains: int = 1, automatic=False):
        self.selections = {
            "geom1_inner_ring_dom": 1,
            "geom1_outer_ring_dom": 1,
            "geom1_cage_dom": cage_domains,
            **{
                f"geom1_roller_partition_{index}_dom": 2
                for index in range(1, roller_count + 1)
            },
        }
        pair_tags = ("cp_all_rollers_inner", "cp_all_rollers_outer")
        self._pairs = _GeometryFakeTags(("ap1", *pair_tags) if automatic else pair_tags)
        self._solid = _GeometryFakePhysics(
            ("dcnt1",), automatic_bound=automatic
        )
        self.measure = _GeometryFakeMeasure()
        spec = BearingSpec()
        self.selections.update({
            "sel_inner_raceway_contact": int(spec.inner_race_outer_radius_mm + 1),
            "sel_outer_raceway_contact": int(spec.outer_race_inner_radius_mm + 1),
            "sel_outer_support_surface": int(spec.outer_diameter_mm / 2 + 1),
        })

    def geom(self, tag):
        assert tag == "geom1"
        return self

    def lengthUnit(self):  # noqa: N802 - COMSOL API
        return "mm"

    def measureFinal(self):  # noqa: N802 - COMSOL API
        return self.measure

    def selection(self, tag: str) -> _GeometryFakeEntities:
        return _GeometryFakeEntities(self.selections[tag])

    def pair(self) -> _GeometryFakeTags:
        return self._pairs

    def physics(self, tag: str) -> _GeometryFakePhysics:
        assert tag == "solid"
        return self._solid


class _GeometryFakeJava:
    def __init__(self, component: _GeometryFakeComponent):
        self._component = component

    def component(self, tag: str) -> _GeometryFakeComponent:
        assert tag == "comp1"
        return self._component


def test_realized_geometry_hard_gate_rejects_split_cage_and_automatic_pairs() -> None:
    spec = BearingSpec()
    passed = audit_built_geometry(
        _GeometryFakeJava(_GeometryFakeComponent(spec.roller_count)), spec
    )
    assert passed.passed

    failed = audit_built_geometry(
        _GeometryFakeJava(
            _GeometryFakeComponent(
                spec.roller_count, cage_domains=12, automatic=True
            )
        ),
        spec,
    )
    assert failed.passed is False
    assert set(failed.errors) >= {
        "cage_single_connected_domain",
        "declared_contact_pairs_only",
        "no_bound_automatic_solid_contact",
    }
    with pytest.raises(BuiltGeometryContractError):
        raise BuiltGeometryContractError(failed)


def test_geometry_gate_rejects_nonempty_half_cylinder_contact_surfaces() -> None:
    spec = BearingSpec()
    component = _GeometryFakeComponent(spec.roller_count)
    component.measure.half = True
    audit = audit_built_geometry(_GeometryFakeJava(component), spec)
    assert not audit.passed
    assert set(audit.errors) == {
        "sel_inner_raceway_contact_full_circumference",
        "sel_outer_raceway_contact_full_circumference",
        "sel_outer_support_surface_full_circumference",
    }


@pytest.mark.parametrize("area_scale", [0.75, 1.1, float("nan")])
def test_geometry_coverage_requires_area_even_with_complete_bounds(area_scale: float) -> None:
    spec = BearingSpec()
    component = _GeometryFakeComponent(spec.roller_count)
    component.measure.area_scale = area_scale
    audit = audit_built_geometry(_GeometryFakeJava(component), spec)
    assert not audit.passed
    assert len(audit.errors) == 3
    assert all(name.endswith("full_circumference") for name in audit.errors)


def test_geometry_coverage_fails_closed_when_measurement_is_unavailable() -> None:
    spec = BearingSpec()
    component = _GeometryFakeComponent(spec.roller_count)
    component.measure = None
    audit = audit_built_geometry(_GeometryFakeJava(component), spec)
    failed_checks = [check for check in audit.checks if not check.passed]
    assert len(failed_checks) == 3
    assert all("error" in check.actual for check in failed_checks)


@pytest.mark.parametrize("direction", list(LoadDirection))
def test_builder_direction_and_continuation_are_deterministic(direction: LoadDirection) -> None:
    spec = variant(load_direction=direction, roller_phase_deg=15)
    code = deterministic_model_code(spec)
    axis = 0 if direction.value.endswith("X") else 1
    sign = "-" if direction.value.startswith("-") else ""
    vector = ["0", "0", "0"]
    direction_vector = ["0", "0", "0"]
    guidance_vector = ["1[N/m^3]", "1[N/m^3]", "1[N/m^3]"]
    vector[axis] = sign + "radial_load/(pi*inner_diameter*bearing_width)"
    direction_vector[axis] = "1"
    guidance_vector[axis] = "1e4[N/m^3]"
    assert f"set('FperArea', {vector!r})" in code
    assert f"preload_inner_radial.set('Direction', {direction_vector!r})" in code
    assert f"spring_inner_ring_guidance.set('kPerArea', {guidance_vector!r})" in code
    continuation = DynamicLoadContinuation().plan(spec)
    assert continuation.target_n == spec.target_radial_load_n
    assert continuation.chunks[-1].values_n[-1] == spec.target_radial_load_n
    assert continuation.max_solves == len(continuation.load_points_n)


class _FakeNode:
    def __init__(self, values: list[float] | None = None) -> None:
        self.properties: dict[str, object] = {}
        self.values = values or []

    def set(self, name: str, value: object) -> None:
        self.properties[name] = value

    def selection(self) -> _FakeNode:
        return self

    def all(self) -> None:
        self.properties["selection"] = "all"

    def getDouble(self, name: str) -> float:  # noqa: N802 - mirrors COMSOL Java API
        return float(self.properties[name])

    def getReal(self) -> list[list[float]]:  # noqa: N802 - mirrors COMSOL Java API
        if {"looplevel", "solnum", "outersolnum"} & self.properties.keys():
            return [[self.values[-1]]]
        return [self.values]


class _FakeNumerical:
    def __init__(self) -> None:
        self.nodes: dict[str, _FakeNode] = {}

    def tags(self) -> list[str]:
        return list(self.nodes)

    def remove(self, tag: str) -> None:
        self.nodes.pop(tag, None)

    def create(self, tag: str, kind: str) -> None:
        values = {
            "EvalGlobal": [0.5, 1.0],
            "MaxVolume": [100.0, 4.5e4],
        }[kind]
        self.nodes[tag] = _FakeNode(values)


class _FakeResult:
    def __init__(self) -> None:
        self.container = _FakeNumerical()

    def numerical(self, tag: str | None = None) -> object:
        return self.container if tag is None else self.container.nodes[tag]


class _FakeSolution:
    def __init__(self) -> None:
        self.stationary = _FakeNode()

    def feature(self, tag: str) -> _FakeNode:
        assert tag == "s1"
        return self.stationary


class _FakeSolutionContainer:
    def __init__(self, solutions: dict[str, _FakeSolution]) -> None:
        self.solutions = solutions

    def tags(self) -> list[str]:
        return list(self.solutions)


class _FakeJavaModel:
    def __init__(self) -> None:
        self.results = _FakeResult()
        self.solutions = {"sol1": _FakeSolution()}

    def result(self) -> _FakeResult:
        return self.results

    def sol(self, tag: str | None = None) -> object:
        return (
            _FakeSolutionContainer(self.solutions)
            if tag is None
            else self.solutions[tag]
        )


def test_solver_tolerance_execution_changes_and_reads_back_stationary_node() -> None:
    java = _FakeJavaModel()
    bindings = apply_solver_relative_tolerance(java, 0.01)
    assert bindings == (
        {
            "solution_tag": "sol1",
            "feature_tag": "s1",
            "property": "stol",
            "requested": 0.01,
            "actual": 0.01,
            "source": "java:Solution/Stationary.set+readback",
        },
    )
    assert java.solutions["sol1"].stationary.properties["stol"] == 0.01


@pytest.mark.parametrize("invalid", [0.0, -1.0, float("inf"), 0.100001])
def test_solver_tolerance_execution_rejects_invalid_values(invalid: float) -> None:
    with pytest.raises(ValueError, match="relative tolerance"):
        apply_solver_relative_tolerance(_FakeJavaModel(), invalid)


def test_target_results_bind_dataset_parameter_step_units_and_solution() -> None:
    evidence = evaluate_target_results(
        _FakeJavaModel(), dataset="dset7", target_load_n=1.0
    )
    assert evidence["selected_parameter_value_n"] == 1.0
    assert evidence["solution_number"] == 2
    assert evidence["stress"]["expression"] == "solid.mises/1[Pa]"
    assert evidence["stress"]["value"] == 4.5e4
    assert evidence["displacement"]["expression"] == "solid.disp/1[m]"


@pytest.mark.parametrize("nonfinite", [float("nan"), float("inf"), -float("inf")])
def test_target_results_reject_any_nonfinite_series_value(
    monkeypatch: pytest.MonkeyPatch, nonfinite: float,
) -> None:
    original = _FakeNumerical.create

    def create(self: _FakeNumerical, tag: str, kind: str) -> None:
        original(self, tag, kind)
        if kind == "MaxVolume":
            self.nodes[tag].values[0] = nonfinite

    monkeypatch.setattr(_FakeNumerical, "create", create)
    with pytest.raises(RuntimeError, match="non-finite"):
        evaluate_target_results(_FakeJavaModel(), dataset="dset7", target_load_n=1.0)


def test_explicit_progress_seed_survives_source_clear_and_is_bounded() -> None:
    class Node:
        def __init__(self) -> None:
            self.properties = {}

        def set(self, name: str, value: object) -> None:
            self.properties[name] = value

        def getString(self, name: str) -> str:  # noqa: N802
            return str(self.properties[name])

    class Solution:
        def __init__(self, owner: object, values: list[float]) -> None:
            self.owner = owner
            self.values = values
            self.variables = Node()

        def isEmpty(self) -> bool:  # noqa: N802
            return not self.values

        def copySolution(self, tag: str) -> None:  # noqa: N802
            self.owner.solutions[tag] = Solution(self.owner, list(self.values))

        def feature(self, tag: str) -> Node:
            assert tag == "v1"
            return self.variables

    class Java:
        def __init__(self) -> None:
            self.solutions = {"sol1": Solution(self, [0.002])}
            self.stationary = Node()

        def sol(self, tag: str) -> Solution:
            return self.solutions[tag]

        def study(self, tag: str) -> object:
            assert tag == "std1"
            return SimpleNamespace(feature=lambda feature: self.stationary)

    java = Java()
    evidence = bind_progress_initial_solution(java)
    java.sol("sol1").values.clear()
    assert java.sol(evidence["seed_solver"]).values == [0.002]
    assert java.stationary.properties["initsol"] == evidence["seed_solver"]
    assert java.sol("sol1").variables.properties == {
        "initmethod": "sol", "initsol": "v2_progress_seed", "solnum": "last",
    }
    with pytest.raises(RuntimeError, match="no converged solution data"):
        bind_progress_initial_solution(java)
    java.sol("sol1").values = [0.003]
    bind_progress_initial_solution(java)
    assert set(java.solutions) == {"sol1", "v2_progress_seed"}
    assert java.sol("v2_progress_seed").values == [0.003]


def test_progress_snapshot_converts_native_scalar_subclasses_for_process_rpc() -> None:
    import pickle

    from comsol_agent.v2.domains.bearing.progress import _json_value

    class NativeScalar(int):
        def __reduce_ex__(self, protocol: int) -> object:
            raise TypeError("Class type incorrect")

    value = _json_value({"geometry": [NativeScalar(1)]})
    assert pickle.loads(pickle.dumps(value)) == {"geometry": [1]}
    assert type(value["geometry"][0]) is int


class _FakeFeatureOwner:
    def __init__(self) -> None:
        self.nodes: dict[str, _FakeNode] = {}

    def feature(self, tag: str) -> _FakeNode:
        return self.nodes.setdefault(tag, _FakeNode())


class _FakeComponent:
    def __init__(self) -> None:
        self.physics_owner = _FakeFeatureOwner()

    def physics(self, tag: str) -> _FakeFeatureOwner:
        assert tag == "solid"
        return self.physics_owner


class _FakeExecutionJava(_FakeJavaModel):
    def __init__(self) -> None:
        super().__init__()
        self.component_owner = _FakeComponent()
        self.study_owner = _FakeFeatureOwner()

    def component(self, tag: str) -> _FakeComponent:
        assert tag == "comp1"
        return self.component_owner

    def study(self, tag: str) -> _FakeFeatureOwner:
        assert tag == "std1"
        return self.study_owner


class _FakeMphModel:
    def __init__(self) -> None:
        self.java = _FakeExecutionJava()
        self.parameters: dict[str, str] = {}

    def parameter(self, name: str, value: str) -> None:
        self.parameters[name] = value


@pytest.mark.parametrize("direction", list(LoadDirection))
def test_parameter_override_executes_load_mesh_direction_and_tolerance(
    direction: LoadDirection,
) -> None:
    previous = BearingSpec()
    requested = variant(
        load_direction=direction,
        target_radial_load_n=25.0,
        mesh_bulk_size_mm=4.0,
        mesh_contact_size_mm=2.0,
        solver_relative_tolerance=0.01,
    )
    mph_model = _FakeMphModel()
    handle = SimpleNamespace(mph_model=mph_model, is_modified=False)
    result = ParameterOverridePath().execute_model(
        handle,
        {
            "previous": spec_input(previous),
            "requested": spec_input(requested),
        },
    )
    assert mph_model.parameters == {
        "radial_load": "25[N]",
        "mesh_bulk_size": "4[mm]",
        "mesh_contact_size": "2[mm]",
    }
    assert result["solver_bindings"][0]["actual"] == 0.01
    axis = 0 if direction.value.endswith("X") else 1
    sign = "-" if direction.value.startswith("-") else ""
    expected_load = ["0", "0", "0"]
    expected_load[axis] = sign + "radial_load/(pi*inner_diameter*bearing_width)"
    if direction != previous.load_direction:
        physics = mph_model.java.component_owner.physics_owner
        assert physics.nodes["load_inner_bore"].properties["FperArea"] == expected_load
    assert handle.is_modified


def test_dynamic_continuation_declares_then_binds_one_observable_load_point() -> None:
    spec = variant(target_radial_load_n=2.0)
    mph_model = _FakeMphModel()
    handle = SimpleNamespace(mph_model=mph_model, is_modified=False)
    result = DynamicLoadContinuation().execute_model(
        handle, {"spec": spec_input(spec)}
    )
    assert result["execution_mode"] == "pointwise"
    assert result["checkpoint_each_success"] is True
    assert result["point_timeout_seconds"] == 900.0
    assert result["load_points_n"][-1] == spec.target_radial_load_n
    configured = DynamicLoadContinuation().execute_model(
        handle,
        {
            "spec": spec_input(spec),
            "point_n": result["load_points_n"][-1],
        },
    )
    stat = mph_model.java.study_owner.nodes["stat"].properties
    assert stat["pname"] == ["radial_load"]
    assert stat["punit"] == ["N"]
    assert stat["preusesol"] == "yes"
    assert float(stat["plistarr"][0]) == spec.target_radial_load_n
    assert configured["configured_point_n"] == 2.0

    resumed = DynamicLoadContinuation().execute_model(
        handle,
        {
            "spec": spec_input(spec),
            "last_converged_n": 0.2,
        },
    )
    assert 0.2 not in resumed["load_points_n"]
    assert all(point > 0.2 for point in resumed["load_points_n"])


def test_adaptive_reaction_continuation_starts_at_measured_force() -> None:
    spec = variant(target_radial_load_n=0.2, load_direction=LoadDirection.POSITIVE_Y)
    plan = build_continuation(
        spec,
        profile=ContinuationProfile.ENGINEERING_PREVIEW,
        refinement=2,
        last_converged_n=0.002,
        adaptive_start_n=0.07626084834214414,
    )
    points = plan.load_points_n
    assert points[0] == pytest.approx(0.07626084834214414)
    assert points[-1] == pytest.approx(0.2)
    assert list(points) == sorted(set(points))
    assert all(point > 0.002 for point in points)

    refined = build_continuation(
        spec,
        profile=ContinuationProfile.ENGINEERING_PREVIEW,
        refinement=2,
        last_converged_n=0.002,
    )
    assert any(point == pytest.approx(0.013) for point in refined.load_points_n)
    assert any(point == pytest.approx(0.014) for point in refined.load_points_n)
    assert any(point == pytest.approx(0.015) for point in refined.load_points_n)
    assert refined.max_solves <= 32


@pytest.mark.parametrize("stol", [0.001, 0.01])
def test_engineering_preview_preserves_specified_tolerance(stol) -> None:
    spec = variant(
        target_radial_load_n=5.0,
        load_direction=LoadDirection.POSITIVE_Y,
        solver_relative_tolerance=stol,
    )
    mph_model = _FakeMphModel()
    handle = SimpleNamespace(mph_model=mph_model, is_modified=False)
    result = DynamicLoadContinuation().execute_model(
        handle,
        {
            "spec": spec_input(spec),
            "profile": ContinuationProfile.ENGINEERING_PREVIEW,
        },
    )
    assert result["profile"] == "engineering_preview"
    assert result["max_solves"] == 4
    assert result["chunks"] == [
        {
            "values_n": [0.0001, 0.05, 0.5, 5.0],
            "reuse_previous_solution": True,
        }
    ]
    assert result["effective_solver_relative_tolerance"] == stol
    assert result["success_criteria"][-1] == "engineering_preview_audit_passed"
    DynamicLoadContinuation().execute_model(
        handle,
        {
            "spec": spec_input(spec),
            "profile": ContinuationProfile.ENGINEERING_PREVIEW,
            "point_n": 0.0001,
        },
    )
    assert mph_model.java.solutions["sol1"].stationary.properties["stol"] == stol


def test_failed_interval_refinement_does_not_jump_past_failed_load() -> None:
    spec = variant(target_radial_load_n=0.2)
    plan = build_continuation(
        spec, profile="engineering_preview", refinement=1,
        last_converged_n=0.002, failure_interval_upper_n=0.003,
        failure_interval_substeps=4,
    )
    assert plan.load_points_n[:4] == pytest.approx((0.00225, 0.0025, 0.00275, 0.003))
    assert plan.load_points_n[-1] == 0.2
    assert plan.max_solves <= 32


def test_registered_contact_strategy_executes_typed_manifest_initialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    strategy = next(
        extension for extension in bearing_extensions()
        if extension.manifest.id == "bearing.contact-nonconvergence"
    )
    monkeypatch.setattr(strategy, "_micro_preload", lambda handle, spec: {
        "initialization_solve_count": 1,
        "adaptive_start_n": 0.0002,
    })
    handle = SimpleNamespace(mph_model=_FakeMphModel(), is_modified=False)
    first = strategy.execute_model(handle, {"spec": spec_input(BearingSpec()), "attempt": 1})
    assert first["initialization_tolerance_bindings"][0]["actual"] == 0.001
    assert first["solver_relative_tolerance_bindings"][0]["actual"] == 0.001
    assert first["continuation_options"]["seed_previous_solution"] is True
    assert first["continuation_options"]["initialization_seed_available"] is True
    second = strategy.execute_model(handle, {
        "spec": spec_input(BearingSpec()), "attempt": 2, "failed_point_n": 0.003,
    })
    assert second["solver_relative_tolerance_bindings"][0]["actual"] == 0.001
    assert second["continuation_options"]["failure_interval_upper_n"] == 0.003
    assert second["continuation_options"]["failure_interval_substeps"] == 4


def test_engineering_preview_collector_does_not_enter_legacy_strict_resolve(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from comsol_agent.v2.domains.bearing import runtime_audit

    collector = runtime_audit.ReviewedStrictAuditCollector(
        BearingSpec(),
        tmp_path,
        case_id="preview-no-resolve",
        acceptance_mode="engineering_preview",
    )
    legacy_marker = object()
    monkeypatch.setattr(runtime_audit, "_reviewed_runtime_module", lambda: legacy_marker)
    monkeypatch.setattr(
        collector,
        "_engineering_preview",
        lambda handle, legacy: {
            "passed": True,
            "same_handle": handle == "already-solved",
            "same_legacy": legacy is legacy_marker,
        },
    )
    assert collector("already-solved") == {
        "passed": True,
        "same_handle": True,
        "same_legacy": True,
    }


def test_builder_rejects_ambiguous_critical_replacements(monkeypatch: pytest.MonkeyPatch) -> None:
    from comsol_agent.v2.domains.bearing import builder as builder_module

    original = reviewed_asset_code()
    load_line = "set('FperArea', ['radial_load/(pi*inner_diameter*bearing_width)', '0', '0'])"
    assert load_line in original
    monkeypatch.setattr(
        builder_module,
        "reviewed_asset_code",
        lambda: original + "\nmodel.component('comp1').physics('solid').feature('duplicate')."
        + load_line,
    )
    spec = BearingSpec(
        roller_count=10,
        inner_diameter_mm=45,
        outer_diameter_mm=90,
        bearing_width_mm=20,
        roller_diameter_mm=7.5,
        roller_length_mm=17,
        pitch_radius_mm=34,
        inner_race_outer_radius_mm=29.5,
        outer_race_inner_radius_mm=38.5,
        cage_inner_radius_mm=29.8,
        cage_outer_radius_mm=38.2,
        cage_pocket_clearance_mm=0.3,
        radial_clearance_mm=1.5,
        roller_phase_deg=7.5,
        target_radial_load_n=1.0,
    )
    with pytest.raises(RuntimeError, match="radial load vector.*found 2"):
        deterministic_model_code(spec)


@pytest.mark.asyncio
async def test_separate_geometry_selection_contact_and_physics_auditors() -> None:
    spec = BearingSpec()
    assert (await BearingGeometryAuditor().audit(spec))["passed"]
    selections = {
        tag: {"entity_count": 1}
        for tag in [
            "sel_inner_raceway_contact",
            "sel_outer_raceway_contact",
            "sel_all_roller_inner_contacts",
            "sel_all_roller_outer_contacts",
            "sel_inner_bore_load_surface",
            "sel_outer_support_surface",
            *[f"sel_roller_{index}_body" for index in range(1, 13)],
        ]
    }
    assert (await BearingSelectionAuditor().audit({"spec": spec, "selections": selections}))[
        "passed"
    ]
    pairs = {
        "cp_all_rollers_inner": {
            "source_named": "sel_all_roller_inner_contacts",
            "destination_named": "sel_inner_raceway_contact",
            "source_entity_count": 12,
            "destination_entity_count": 2,
        },
        "cp_all_rollers_outer": {
            "source_named": "sel_all_roller_outer_contacts",
            "destination_named": "sel_outer_raceway_contact",
            "source_entity_count": 12,
            "destination_entity_count": 2,
        },
    }
    assert (await BearingContactAuditor().audit({"pairs": pairs}))["passed"]
    results = result_evidence(spec)
    physical = await BearingPhysicalAuditor().audit(
        {
            "spec": spec,
            "metrics": {
                "returned_target_load_n": spec.target_radial_load_n,
                "applied_load_n": spec.target_radial_load_n,
                "support_reaction_n": -spec.target_radial_load_n,
                "outer_contact_resultant_n": spec.target_radial_load_n * 0.999,
                "stabilization_force_n": spec.target_radial_load_n * 1e-5,
                "loaded_zone_direction": "+X",
            },
            "native_plot": "artifact://plot.png",
            "native_plot_evidence": {
                "success": True,
                "expression": "solid.mises",
                "unit": "Pa",
                "dataset": results["dataset"],
                "solution_number": results["solution_number"],
                "numerical_max_pa": results["stress"]["value"],
            },
            "result_evidence": results,
            "solver_evidence": {
                "requested": spec.solver_relative_tolerance,
                "bindings": [
                    {
                        "property": "stol",
                        "actual": spec.solver_relative_tolerance,
                    }
                ],
            },
            "solved_mph": "artifact://solved.mph",
        }
    )
    assert physical["passed"]
    assert len(physical["checks"]) == 14


@pytest.mark.asyncio
async def test_physics_auditor_does_not_accept_solve_without_force_evidence() -> None:
    result = await BearingPhysicalAuditor().audit(
        {
            "spec": BearingSpec(),
            "metrics": {"max_von_mises_pa": 1e6, "max_displacement_m": 1e-7},
            "native_plot": "artifact://plot.png",
            "solved_mph": "artifact://solved.mph",
        }
    )
    assert not result["passed"]
    assert "target_step_returned" in result["errors"]
    assert "support_reaction_balance" in result["errors"]


@pytest.mark.asyncio
async def test_engineering_preview_accepts_approximate_stress_without_force_balance() -> None:
    spec = BearingSpec()
    results = result_evidence(spec)
    subject = {
        "spec": spec,
        "metrics": {
            "returned_target_load_n": spec.target_radial_load_n,
            "applied_load_n": spec.target_radial_load_n,
            "support_reaction_n": spec.target_radial_load_n * 0.5,
            "outer_contact_resultant_n": spec.target_radial_load_n * 0.4,
            "stabilization_force_n": spec.target_radial_load_n * 0.2,
            "loaded_zone_direction": "-Y",
        },
        "result_evidence": results,
        "solver_evidence": {
            "requested": spec.solver_relative_tolerance,
            "bindings": [
                {
                    "property": "stol",
                    "actual": spec.solver_relative_tolerance,
                }
            ],
        },
        "native_plot": "artifact://plot.png",
        "native_plot_evidence": {
            "success": True,
            "expression": "solid.mises",
            "unit": "Pa",
            "dataset": results["dataset"],
            "solution_number": results["solution_number"],
            "numerical_max_pa": results["stress"]["value"],
        },
        "preview_policy": {
            "expected_pa": results["stress"]["value"] * 1.1,
            "relative_tolerance": 0.2,
        },
        "strict_balance_errors": [
            "support_reaction_balance",
            "outer_contact_balance",
            "stabilization_ratio",
            "loaded_zone_direction",
        ],
        "solved_mph": "artifact://solved.mph",
    }

    strict = await BearingPhysicalAuditor().audit(subject)
    preview = await BearingEngineeringPreviewAuditor().audit(subject)

    assert strict["passed"] is False
    assert preview["passed"] is True
    mismatched = {"requested": 0.001, "bindings": [{"property": "stol", "actual": 0.01}]}
    for bad_binding in ({}, mismatched):
        rejected = await BearingEngineeringPreviewAuditor().audit(
            dict(subject, solver_evidence=bad_binding)
        )
        assert not rejected["passed"]
        assert "solver_relative_tolerance" in rejected["errors"]
    assert preview["evidence"]["promotion_eligible"] is False
    assert set(preview["evidence"]["strict_balance_warnings"]) == {
        "support_reaction_balance",
        "outer_contact_balance",
        "stabilization_ratio",
        "loaded_zone_direction",
    }


@pytest.mark.asyncio
async def test_engineering_preview_rejects_stress_outside_configured_range() -> None:
    spec = BearingSpec()
    results = result_evidence(spec)
    results["stress"]["value"] = 5.0e10
    preview = await BearingEngineeringPreviewAuditor().audit(
        {
            "spec": spec,
            "result_evidence": results,
            "native_plot": "artifact://plot.png",
            "native_plot_evidence": {
                "success": True,
                "expression": "solid.mises",
                "unit": "Pa",
                "dataset": results["dataset"],
                "solution_number": results["solution_number"],
                "numerical_max_pa": results["stress"]["value"],
            },
        }
    )

    assert preview["passed"] is False
    assert "approximate_stress" in preview["errors"]


@pytest.mark.asyncio
async def test_physics_auditor_rejects_cross_dataset_stress_and_plot() -> None:
    spec = BearingSpec()
    results = result_evidence(spec)
    plot = {
        "success": True,
        "expression": "solid.mises",
        "unit": "Pa",
        "dataset": "dset_wrong",
        "solution_number": results["solution_number"],
        "numerical_max_pa": results["stress"]["value"],
    }
    result = await BearingPhysicalAuditor().audit(
        {
            "spec": spec,
            "metrics": {
                "returned_target_load_n": spec.target_radial_load_n,
                "applied_load_n": spec.target_radial_load_n,
                "support_reaction_n": spec.target_radial_load_n,
                "outer_contact_resultant_n": spec.target_radial_load_n,
                "stabilization_force_n": 0.0,
                "loaded_zone_direction": "+X",
            },
            "result_evidence": results,
            "solver_evidence": {
                "requested": spec.solver_relative_tolerance,
                "bindings": [
                    {
                        "property": "stol",
                        "actual": spec.solver_relative_tolerance,
                    }
                ],
            },
            "native_plot": "artifact://plot.png",
            "native_plot_evidence": plot,
            "solved_mph": "artifact://solved.mph",
        }
    )
    assert not result["passed"]
    assert "native_plot" in result["errors"]


def registry() -> ExtensionRegistry:
    root = Path(__file__).resolve().parents[1]
    permissions = PermissionSet(
        filesystem="write", shell="execute", comsol="solve", network="server"
    )
    loader = ExtensionLoader(
        trusted_manifest_roots=[root],
        trusted_code_roots=[root],
        compatibility=CompatibilityPolicy(agent_version="2.0", comsol_version="6.2"),
        permissions=PermissionPolicy(permissions),
    )
    return ExtensionRegistry(loader)


@pytest.mark.asyncio
async def test_all_bearing_extension_kinds_register_resolve_disable_and_remove() -> None:
    selected = registry()
    extensions = bearing_extensions()
    for extension in extensions:
        await selected.register(extension)
    async with selected.snapshot() as snapshot:
        builder = snapshot.resolve(
            ExtensionKind.BUILDER,
            "bearing.cylindrical-roller.build",
            ResolutionContext(domain="bearing", signature={"family": "cylindrical_roller"}),
        )
        assert len(builder) == 1
        paths = snapshot.candidates(
            ExtensionKind.DETERMINISTIC_PATH,
            "bearing.parameter-override",
            ResolutionContext(domain="bearing"),
        )
        assert len(paths) == 1
        strategies = snapshot.candidates(
            ExtensionKind.SOLVER_STRATEGY,
            "repair",
            ResolutionContext(
                domain="bearing", signature={"error_code": "NON_CONVERGENCE"}
            ),
        )
        assert [item.manifest.id for item in strategies] == [
            "bearing.contact-nonconvergence"
        ]
    await selected.disable("bearing.cylindrical-roller.skill")
    selected.unregister("bearing.cylindrical-roller.skill")
    assert len(extensions) == 10


@pytest.mark.asyncio
async def test_manifest_discovery_loads_complete_plugin_without_kernel_edits() -> None:
    selected = registry()
    manifest_root = (
        Path(__file__).resolve().parents[1]
        / "comsol_agent"
        / "v2"
        / "domains"
        / "bearing"
        / "manifests"
    )
    candidates = selected.discover([manifest_root])
    assert len(candidates) == 10
    assert all(selected.validate(candidate).valid for candidate in candidates)
    registrations = await selected.load_and_register(candidates)
    assert all(registration.error is None for registration in registrations)
    async with selected.snapshot() as snapshot:
        assert snapshot.versions["bearing.cylindrical-roller.builder"] == "1.2.0"
        assert snapshot.versions["bearing.cylindrical-roller.skill"] == "1.1.0"
        assert snapshot.versions["bearing.contact-nonconvergence"] == "1.2.0"


def test_kernel_stays_domain_neutral() -> None:
    root = Path(__file__).resolve().parents[1]
    for path in (root / "comsol_agent" / "v2" / "kernel").glob("*.py"):
        source = path.read_text(encoding="utf-8").lower()
        assert "bearing" not in source
        assert "roller" not in source
