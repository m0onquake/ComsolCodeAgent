"""Offline regression checks for the component corpus. No COMSOL license needed."""

import json
from copy import deepcopy
from math import log, pi, sqrt

import pytest

from examples.bearing_seeds import audit, library, models


def roller():
    line_load = 100000.0
    a = sqrt(4 * line_load * 0.005 * 2 * 0.91 / (pi * 210e9))
    return dict(
        drive_reaction=-line_load / 2,
        drive_y=-3e-6,
        base_reaction=line_load / 2,
        normal=line_load / 2,
        moment=line_load * a**2 / 8,
        peak=2 * line_load / (pi * a),
    )


def test_roller_sign_moment_and_nonfinite():
    v = roller()
    assert all(x["passed"] for x in audit.check_case("roller", v).values())
    v["base_reaction"] *= -1
    v["moment"] *= 2
    checks = audit.check_case("roller", v)
    assert not checks["support_N_per_m"]["passed"]
    assert not checks["Hertz_equivalent_half_width_m"]["passed"]
    with pytest.raises(ValueError, match="compressive"):
        audit.check_case("roller", dict(v, normal=0))
    with pytest.raises(ValueError, match="nonfinite"):
        audit.check_case("roller", dict(v, peak=float("nan")))


def test_lame_support_and_thermal_balance():
    ring = dict(
        reaction_x=-3600,
        reaction_y=-3600,
        inner_area=pi * 0.02 * 0.009 / 2,
        outer_area=pi * 0.027 * 0.009 / 2,
        inner_hoop=68.632219e6,
        outer_hoop=48.632219e6,
        inner_ur=7.10783e-6,
        outer_ur=6.25271e-6,
    )
    assert all(x["passed"] for x in audit.check_case("ring", ring).values())
    ring.update(reaction_y=3600, inner_hoop=48e6)
    checks = audit.check_case("ring", ring)
    assert not checks["reaction_y_N"]["passed"]
    assert not checks["inner_hoop_Pa"]["passed"]
    q = 2 * pi * 0.018 * 46 * 40 / log(40 / 35)
    thermal = dict(
        inner_area=2 * pi * 0.035 * 0.018,
        outer_area=2 * pi * 0.04 * 0.018,
        inner_T=353.15,
        outer_T=313.15,
        inner_heat=-q,
        outer_heat=q,
    )
    assert all(x["passed"] for x in audit.check_case("thermal", thermal).values())
    thermal["outer_heat"] *= 1.003
    checks = audit.check_case("thermal", thermal)
    assert checks["outer_heat_W"]["passed"]
    assert not checks["energy_balance_W"]["passed"]


def test_import_recomputes_mesh_physics_and_reopen():
    v = roller()
    entry = dict(
        measured=v,
        checks=audit.check_case("roller", v),
        parameters=models.CASES["roller"],
        solution="sol1",
        dataset="dset1",
        solnum=1,
        stol=1e-5,
    )
    results = {
        level + "_" + kind: dict(deepcopy(entry), elements=n)
        for level, n in (("coarse", 50), ("fine", 100))
        for kind in ("measurements", "reopened")
    }
    data = dict(case="roller", results=results, mesh=audit.mesh_checks("roller", v, v))
    assert library.validate_results(data)["elements"] == 100
    changed = results["fine_reopened"]
    changed["measured"]["peak"] *= 1.03
    with pytest.raises(ValueError, match="physical"):
        library.validate_results(data)
    changed["checks"] = audit.check_case("roller", changed["measured"])
    with pytest.raises(ValueError, match="reloaded"):
        library.validate_results(data)
    results["fine_measurements"] = deepcopy(changed)
    data["mesh"] = audit.mesh_checks("roller", v, changed["measured"])
    with pytest.raises(ValueError, match="mesh"):
        library.validate_results(data)


def test_fail_closed_before_publishing(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "ROOT", tmp_path)
    run = tmp_path / "example"
    run.mkdir()
    manifest = dict(
        case="roller",
        schema="bearing-component-benchmark/1",
        run_id=run.name,
        passed=False,
        stage="solve",
    )
    (run / "audit.json").write_text(json.dumps(manifest))
    db = tmp_path / "db.json"
    with pytest.raises(ValueError, match="no successful audit"):
        library.publish([run], db)
    assert not db.exists()


def test_seed_database_is_non_executable_and_versioned():
    records = json.loads(library.DB.read_text())["records"]
    assert {r["structured"]["case"] for r in records} == {"roller", "ring", "thermal"}
    for record in records:
        assert record["status"] == "candidate"
        assert record["type"] == "observation"
        assert record["structured"]["promotion_eligible"] is False
        assert record["provenance"]["comsol_version"] == "6.2.0.290"
        assert all(c["passed"] for c in record["structured"]["checks"].values())
        assert all(c["passed"] for c in record["structured"]["mesh"].values())
    assert library.context("assembly") == []


def test_missing_evidence_excludes_context(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "ROOT", tmp_path)
    assert library.context("roller") == []
