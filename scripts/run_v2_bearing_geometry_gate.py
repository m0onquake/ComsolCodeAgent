"""Run fresh COMSOL A/B-only gates for the V2 bearing geometry contract."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from comsol_agent.tools.comsol.client import COMSOLClient
from comsol_agent.v2.domains.bearing import BearingSpec, LoadDirection
from comsol_agent.v2.domains.bearing.builder import CylindricalRollerBearingBuilder
from comsol_agent.v2.domains.bearing.models import BUILDER_VERSION


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cases() -> dict[str, BearingSpec]:
    return {
        "small-8-zero-clearance": BearingSpec(
            roller_count=8,
            inner_diameter_mm=30,
            outer_diameter_mm=65,
            bearing_width_mm=15,
            roller_diameter_mm=6,
            roller_length_mm=13,
            pitch_radius_mm=25,
            inner_race_outer_radius_mm=22,
            outer_race_inner_radius_mm=28,
            cage_inner_radius_mm=22.2,
            cage_outer_radius_mm=27.8,
            cage_pocket_clearance_mm=0.2,
            radial_clearance_mm=0,
            roller_phase_deg=11.25,
            load_direction=LoadDirection.POSITIVE_Y,
            target_radial_load_n=0.2,
            mesh_bulk_size_mm=4,
            mesh_contact_size_mm=2,
            provenance={"source": "fresh builder-1.1 geometry gate"},
        ),
        "baseline-12-zero-clearance": BearingSpec(
            target_radial_load_n=10,
            provenance={"source": "fresh builder-1.1 geometry gate"},
        ),
        "medium-10-clearance": BearingSpec(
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
            load_direction=LoadDirection.NEGATIVE_X,
            target_radial_load_n=1,
            provenance={"source": "fresh builder-1.1 geometry gate"},
        ),
        "large-16-clearance": BearingSpec(
            roller_count=16,
            inner_diameter_mm=60,
            outer_diameter_mm=110,
            bearing_width_mm=20,
            roller_diameter_mm=6,
            roller_length_mm=16,
            pitch_radius_mm=45,
            inner_race_outer_radius_mm=41.75,
            outer_race_inner_radius_mm=48.25,
            cage_inner_radius_mm=43,
            cage_outer_radius_mm=47,
            cage_pocket_clearance_mm=0.2,
            radial_clearance_mm=0.5,
            roller_phase_deg=5.625,
            load_direction=LoadDirection.NEGATIVE_Y,
            target_radial_load_n=2,
            mesh_bulk_size_mm=6,
            mesh_contact_size_mm=2.5,
            provenance={"source": "fresh builder-1.1 geometry gate"},
        ),
    }


def _run_case(client: COMSOLClient, root: Path, name: str, spec: BearingSpec) -> dict[str, Any]:
    run_id = uuid4().hex
    model_name = f"v2_geom_11_{name.replace('-', '_')}_{run_id[:12]}"
    case_root = root / name / run_id
    case_root.mkdir(parents=True, exist_ok=False)
    mph_path = case_root / f"{model_name}.mph"
    started = monotonic()
    evidence: dict[str, Any] = {
        "schema": "bearing-geometry-gate@1.1.0",
        "case": name,
        "run_id": run_id,
        "model_name": model_name,
        "started_at": datetime.now(UTC).isoformat(),
        "spec": spec.model_dump(mode="json"),
        "solve_attempted": False,
        "status": "running",
    }
    handle = client.create(model_name)
    try:
        builder_input = spec.model_dump(
            mode="json", exclude={"topology_signature", "build_signature"}
        )
        result = CylindricalRollerBearingBuilder().execute_model(
            handle, builder_input
        )
        handle.mph_model.build()
        handle.mph_model.mesh()
        client.save(model_name, mph_path)
        evidence.update(
            {
                "status": "passed",
                "builder": result,
                "mph": str(mph_path),
                "mph_sha256": _sha256(mph_path),
            }
        )
    except Exception as error:
        evidence.update(
            {
                "status": "failed",
                "error_type": type(error).__name__,
                "error": str(error),
            }
        )
        audit = getattr(error, "audit", None)
        if audit is not None:
            evidence["geometry_hard_audit"] = audit.model_dump(mode="json")
    finally:
        evidence["elapsed_seconds"] = monotonic() - started
        evidence["finished_at"] = datetime.now(UTC).isoformat()
        (case_root / "geometry_gate_evidence.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        client.close(model_name)
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=[*_cases(), "all"], default="all")
    parser.add_argument("--cores", type=int, default=4)
    parser.add_argument("--version", default="6.2")
    parser.add_argument(
        "--artifact-root",
        type=Path,
        default=Path("reports/v2_bearing_geometry_gate_1_1"),
    )
    args = parser.parse_args()
    selected = _cases()
    if args.case != "all":
        selected = {args.case: selected[args.case]}
    root = args.artifact_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    client = COMSOLClient.get_instance()
    results: list[dict[str, Any]] = []
    try:
        client.start(cores=args.cores, version=args.version, port=0)
        for name, spec in selected.items():
            result = _run_case(client, root, name, spec)
            results.append(result)
            print(json.dumps({"case": name, "status": result["status"]}))
    finally:
        COMSOLClient.reset_instance()
    index = {
        "schema": "bearing-geometry-gate-index@1.1.0",
        "created_at": datetime.now(UTC).isoformat(),
        "builder_version": BUILDER_VERSION,
        "results": results,
        "passed": bool(results) and all(item["status"] == "passed" for item in results),
    }
    index_path = root / f"geometry-gate-index-{uuid4().hex}.json"
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(index_path)
    return 0 if index["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
