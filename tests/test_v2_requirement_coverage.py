"""G1 production intake gate with fake model responses and runtime spies."""

import json
from unittest.mock import Mock

import pytest

from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.model_gateway import FakeBackend
from comsol_agent.v2.web import bearing
from comsol_agent.v2.web.session import RunControl, TurnRequest

GEOMETRY = {
    "roller_count": 12,
    "inner_diameter_mm": 40,
    "outer_diameter_mm": 80,
    "bearing_width_mm": 18,
    "roller_diameter_mm": 8,
    "roller_length_mm": 16,
    "pitch_radius_mm": 31,
    "cage_inner_radius_mm": 27.2,
    "cage_outer_radius_mm": 34.8,
    "inner_race_outer_radius_mm": 27,
    "outer_race_inner_radius_mm": 35,
    "radial_clearance_mm": 0,
    "load_direction": "+X",
    "target_radial_load_n": 7,
}
FULL = "建立三维单列圆柱滚子轴承，" + json.dumps(GEOMETRY)


def ready(values):
    return {"status": "ready", "explicit_fields": list(values), **values}


async def run(tmp_path, monkeypatch, requirement, draft, *, events, current=None, route=None):
    outputs = [ready(draft)]
    if route:
        outputs.append({"route": route, "rationale": "existing registered path"})
    fake = FakeBackend(outputs)
    monkeypatch.setattr(bearing, "create_provider", lambda *a, **kw: None)
    monkeypatch.setattr(bearing, "ProviderBackend", lambda *a, **kw: fake)
    runtime = Mock(side_effect=AssertionError("runtime must stay unused"))
    monkeypatch.setattr(bearing, "ComsolRuntime", runtime)

    async def emit(kind, phase, status, source, message, data):
        events[phase] = data

    driver = bearing.BearingV2Driver(output_root=tmp_path)
    request = TurnRequest(
        "s",
        "turn",
        requirement,
        "plan_only" if route else "live",
        current.model_dump(exclude={"topology_signature", "build_signature"}) if current else None,
        None,
    )
    try:
        return await driver.run(request, RunControl(), emit)
    finally:
        runtime.assert_not_called()
        assert len(fake.requests) == (2 if route else 1)


@pytest.mark.parametrize(
    ("text", "draft", "current", "status", "reason"),
    [
        (
            "做圆柱滚子轴承，+X方向7 N",
            {"load_direction": "+X", "target_radial_load_n": 7},
            None,
            "clarification",
            "roller_count",
        ),
        (FULL + "，径向游隙 1.5 mm", GEOMETRY, None, "clarification", "1.5 mm"),
        ("直径游隙 20 μm", {}, BearingSpec(), "clarification", "20 μm"),
        (FULL + "，要求求解热固耦合温度场", GEOMETRY, None, "unsupported", "热固耦合"),
        (FULL + "，参考导热例子并进行热固耦合", GEOMETRY, None, "unsupported", "热固耦合"),
        (FULL + "，另外施加轴向载荷 20 N", GEOMETRY, None, "unsupported", "轴向载荷"),
        (FULL + "，热源 20 W", GEOMETRY, None, "unsupported", "热源"),
        (FULL + "，过盈量 20 μm", GEOMETRY, None, "unsupported", "过盈量"),
        (FULL + "，要求严格物理验证", GEOMETRY, None, "clarification", "strict_verified"),
        ("改为深沟球轴承", {}, BearingSpec(), "unsupported", "球轴承"),
        (
            "载荷由 7 N 改成 9 N",
            {"target_radial_load_n": 7},
            BearingSpec(target_radial_load_n=7),
            "clarification",
            "9 N",
        ),
        (
            "改成−Y方向0.002 kN",
            {"load_direction": "+Y", "target_radial_load_n": 2},
            BearingSpec(),
            "clarification",
            "−Y",
        ),
    ],
)
@pytest.mark.asyncio
async def test_uncovered_physics_stops_live_before_planner_and_runtime(
    tmp_path,
    monkeypatch,
    text,
    draft,
    current,
    status,
    reason,
):
    events = {}
    with pytest.raises(RuntimeError, match=reason):
        await run(tmp_path, monkeypatch, text, draft, current=current, events=events)
    assert events["intake"]["error_class"] == f"intake_{status}"
    assert events["intake"]["evidence"]["call_counts"] == {"planner": 0, "runtime": 0}
    assert "retrieve" not in events


@pytest.mark.asyncio
async def test_full_spec_and_thermal_reference_preserve_sources(tmp_path, monkeypatch):
    events = {}
    result = await run(
        tmp_path,
        monkeypatch,
        FULL + "，仅参考热流校核，不求解温度场",
        GEOMETRY,
        events=events,
        route="deterministic_rebuild",
    )
    records = events["intake"]["coverage"]["records"]
    assert {r["target_field"] for r in records if r["source"] == "explicit"} >= GEOMETRY.keys()
    assert any(r["status"] == "reference" and "热流" in r["original"] for r in records)
    assert result.specification["target_radial_load_n"] == 7


@pytest.mark.asyncio
async def test_load_change_stays_parameter_only(tmp_path, monkeypatch):
    events = {}
    result = await run(
        tmp_path,
        monkeypatch,
        "载荷由 7 N 改成 9 N",
        {"target_radial_load_n": 9},
        current=BearingSpec(target_radial_load_n=7),
        events=events,
        route="parameter_override",
    )
    assert result.specification["target_radial_load_n"] == 9
    assert events["plan"]["change_set"]["route"] == "parameter_override"
    assert not events["plan"]["llm_full_model_rewrite"]
    assert events["plan"]["call_counts"] == {"planner": 1, "runtime": 0}


@pytest.mark.asyncio
async def test_manual_prose_preserves_units_grouped_dimensions_and_reference(tmp_path, monkeypatch):
    text = (
        "建立三维单列圆柱滚子轴承，12 个滚子，内径 40 mm、外径 80 mm、宽 18 mm，"
        "滚子直径 8 mm、长 16 mm，节圆半径 31 mm，内滚道半径 27 mm、外滚道半径 35 mm，"
        "保持架内外半径 27.2 和 34.8 mm，兜孔间隙 200 μm，径向游隙 0 mm，"
        "初始相位 0 度，径向载荷 +X 方向 0.007 kN。参考滚子接触校核方法。"
    )
    events = {}
    await run(
        tmp_path,
        monkeypatch,
        text,
        {**GEOMETRY, "cage_pocket_clearance_mm": 0.2, "roller_phase_deg": 0},
        events=events,
        route="deterministic_rebuild",
    )
    records = events["intake"]["coverage"]["records"]
    for field, unit in (("cage_inner_radius_mm", "mm"), ("target_radial_load_n", "kN")):
        record = next(
            r for r in records if r["target_field"] == field and r["source"] == "explicit"
        )
        assert record["unit"] == unit
        assert text[record["start"] : record["end"]] == record["original"]


@pytest.mark.asyncio
async def test_gap_consistent_proposal_still_exposes_geometry_conflict(tmp_path, monkeypatch):
    values = {**GEOMETRY, "radial_clearance_mm": 1.5}
    with pytest.raises(RuntimeError, match=r"1.5 mm.*26.25 mm.*27 mm"):
        await run(tmp_path, monkeypatch, json.dumps(values), values, events={})


@pytest.mark.asyncio
async def test_positive_gap_with_compatible_geometry_needs_registered_physics(
    tmp_path,
    monkeypatch,
):
    values = {
        **GEOMETRY,
        "radial_clearance_mm": 1.5,
        "inner_race_outer_radius_mm": 26.25,
        "outer_race_inner_radius_mm": 35.75,
    }
    events = {}
    with pytest.raises(RuntimeError, match="1.5 mm 缺少可信"):
        await run(tmp_path, monkeypatch, json.dumps(values), values, events=events)
    assert events["intake"]["error_class"] == "intake_unsupported"


@pytest.mark.asyncio
async def test_missing_registered_auditor_stops_before_planning(tmp_path, monkeypatch):
    extensions = bearing.bearing_extensions()
    monkeypatch.setattr(
        bearing,
        "bearing_extensions",
        lambda: [
            extension
            for extension in extensions
            if "bearing.engineering-preview.audit" not in extension.manifest.capabilities
        ],
    )
    events = {}
    with pytest.raises(RuntimeError, match="Registry.*bearing.engineering-preview.audit"):
        await run(tmp_path, monkeypatch, FULL, GEOMETRY, events=events)
    assert events["intake"]["evidence"]["call_counts"] == {"planner": 0, "runtime": 0}
