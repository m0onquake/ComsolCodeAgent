"""Serial catalogue delivery through the production natural-language Agent."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import math
from pathlib import Path
from time import monotonic
from uuid import uuid4

from comsol_agent.v2.domains.bearing import BearingSpec
from comsol_agent.v2.web import BearingV2Driver, JsonSessionStore, V2SessionManager

CATALOGUE = Path(__file__).resolve().parents[1] / "docs/v2/model_cases.json"


def select_cases(ids: list[str], catalogue: Path = CATALOGUE) -> list[dict]:
    available = {case["id"]: case for case in json.loads(catalogue.read_text())["cases"]}
    if len(ids) != len(set(ids)) or set(ids) - available.keys():
        raise ValueError("unknown or duplicate case IDs")
    selected = [available[key] for key in ids]
    for case in selected:
        BearingSpec.model_validate(case["specification"])
    return selected


def requirement_for(case: dict) -> str:
    return (
        "Create a 3D single-row cylindrical roller bearing. Use exactly these parameters, "
        "with mm for geometry and mesh, N for load, degrees for phase: "
        + json.dumps(case["specification"], ensure_ascii=False)
        + ". Deliver an engineering preview with target stress, displacement, "
        "native plot and solved MPH."
    )


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def delivery_checks(case: dict, snapshot: dict, events: list[dict]) -> tuple[dict, dict]:
    audits = [event["data"] for event in events if event["kind"] == "audit"]
    strict = next((a for a in audits if a.get("kind") == "bearing_strict_physics"), {})
    result = (strict.get("evidence") or {}).get("result_evidence") or {}
    artifacts = snapshot.get("artifacts") or []
    hashes = bool(artifacts)
    for item in artifacts:
        try:
            hashes = (
                hashes and bool(item.get("sha256")) and sha256(Path(item["uri"])) == item["sha256"]
            )
        except OSError:
            hashes = False
    complete = next(
        (e for e in reversed(events) if e["kind"] == "session" and e["status"] == "completed"), {}
    )
    manifest = (complete.get("data") or {}).get("manifest") or {}
    tools = [
        r["action"]["tool"]
        for r in manifest.get("action_records", [])
        if r["observation"]["success"]
    ]
    spec = snapshot.get("specification") or {}
    stress, displacement = result.get("stress") or {}, result.get("displacement") or {}
    finite_results = all(
        isinstance(field.get("value"), (int, float))
        and math.isfinite(field["value"])
        and field.get("success") is True
        and field.get("expression") == expression
        for field, expression in ((stress, "solid.mises/1[Pa]"), (displacement, "solid.disp/1[m]"))
    )
    checks = {
        "finite_target_results": finite_results,
        "specification_matches": all(spec.get(k) == v for k, v in case["specification"].items()),
        "engineering_preview_accepted": snapshot.get("verification_level")
        == "engineering_preview_accepted",
        "target_step": isinstance(result.get("selected_parameter_value_n"), (int, float))
        and math.isclose(
            result["selected_parameter_value_n"],
            case["specification"]["target_radial_load_n"],
            rel_tol=1e-9,
            abs_tol=1e-12,
        ),
        "native_plot_and_mph": any(a.get("media_type") == "image/png" for a in artifacts)
        and any(a.get("name") == "solved.mph" for a in artifacts),
        "artifact_hashes": hashes,
        "retrieval": any(e["kind"] == "retrieval" and "result" in e["data"] for e in events),
        "route": bool(manifest.get("routing_decisions")),
        "executed_dag": tools == ["bearing.agent.static-validate", "bearing.workflow.execute"],
        "memory_written": any(
            e["phase"] == "memory_sink" and e["data"].get("status") == "written" for e in events
        ),
        "same_trace": bool(manifest) and manifest.get("trace_id") == snapshot.get("active_turn_id"),
    }
    return checks, result


async def deliver_case(
    case: dict, *, output_root: Path, memory_path: Path, timeout_seconds: float, cores: int
) -> dict:
    started = monotonic()
    requirement = requirement_for(case)
    driver = BearingV2Driver(
        output_root=output_root,
        memory_path=memory_path,
        cores=cores,
        timeout_seconds=timeout_seconds,
        initialize_contact=case.get("initialize_contact", False),
    )
    manager = V2SessionManager(driver, store=JsonSessionStore(output_root / "sessions"))
    created = await manager.create(requirement)
    session_id = created["session_id"]
    events = []
    print(f"case={case['id']} session_id={session_id}", flush=True)
    async for event in manager.events(session_id):
        events.append(event.model_dump(mode="json"))
        print(f"[{case['id']}] {event.phase} {event.status}: {event.message}", flush=True)
    snapshot = manager.snapshot(session_id)
    checks, result = delivery_checks(case, snapshot, events)
    summary = {
        "case_id": case["id"],
        "geometry_group": case.get("geometry_group"),
        "session_id": session_id,
        "trace_id": snapshot.get("active_turn_id"),
        "memory_path": str(memory_path),
        "initialize_contact": case.get("initialize_contact", False),
        "success": all(checks.values()),
        "checks": checks,
        "elapsed_seconds": monotonic() - started,
        "target_load_n": case["specification"]["target_radial_load_n"],
        "stress": result.get("stress"),
        "displacement": result.get("displacement"),
        "verification_level": snapshot["verification_level"],
        "artifacts": snapshot.get("artifacts"),
        "failure": snapshot.get("failure"),
    }
    target = output_root / session_id / "agent_delivery.json"
    save_json(
        target,
        {
            **summary,
            "requirement": requirement,
            "specification": case["specification"],
            "snapshot": snapshot,
            "events": events,
        },
    )
    summary.update(evidence_path=str(target), evidence_sha256=sha256(target))
    return summary


async def run_batch(
    *,
    output_root: Path,
    memory_path: Path,
    case_ids: list[str],
    confirmed_cases: frozenset[str] = frozenset(),
    initialize_contact_cases: frozenset[str] = frozenset(),
    cores: int = 4,
    timeout_seconds: float = 5400,
    catalogue: Path = CATALOGUE,
    deliver=deliver_case,
) -> dict:
    cases = select_cases(case_ids, catalogue)
    if initialize_contact_cases - set(case_ids):
        raise ValueError("initialization overrides must name selected cases")
    cases = [
        {**case, "initialize_contact": True} if case["id"] in initialize_contact_cases else case
        for case in cases
    ]
    output_root, memory_path = output_root.resolve(), memory_path.resolve()
    batch_id = uuid4().hex
    batch_root = output_root / batch_id
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    with memory_path.with_suffix(".delivery.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another delivery owns this shared memory store") from exc
        batch = {
            "batch_id": batch_id,
            "memory_path": str(memory_path),
            "case_ids": case_ids,
            "cores": cores,
            "timeout_seconds": timeout_seconds,
            "confirmed_cases": sorted(confirmed_cases),
            "initialize_contact_cases": sorted(initialize_contact_cases),
            "serial": True,
            "cases": [],
        }
        save_json(batch_root / "batch_summary.json", batch)
        for case in cases:
            if case.get("requires_input_confirmation") and case["id"] not in confirmed_cases:
                item = {
                    "case_id": case["id"],
                    "success": False,
                    "status": "awaiting_specification_confirmation",
                    "specification": case["specification"],
                }
            else:
                try:
                    item = await deliver(
                        case,
                        output_root=batch_root / case["id"],
                        memory_path=memory_path,
                        cores=cores,
                        timeout_seconds=timeout_seconds,
                    )
                except Exception as exc:
                    item = {
                        "case_id": case["id"],
                        "success": False,
                        "status": "entrypoint_failure",
                        "error_type": type(exc).__name__,
                        "message": str(exc),
                    }
                    save_json(batch_root / case["id"] / "entrypoint_failure.json", item)
            batch["cases"].append(item)
            save_json(batch_root / "batch_summary.json", batch)
            if (item.get("failure") or {}).get("termination_confirmed") is False:
                batch["stopped_reason"] = "unconfirmed_worker_termination"
                break
        batch["success"] = len(batch["cases"]) == len(cases) and all(
            item["success"] for item in batch["cases"]
        )
        save_json(batch_root / "batch_summary.json", batch)
        print(f"batch_summary={batch_root / 'batch_summary.json'}", flush=True)
        return batch


async def run(output_root: Path) -> bool:
    return (
        await run_batch(
            output_root=output_root,
            memory_path=output_root / "memory.json",
            case_ids=["medium-10-pos-y"],
        )
    )["success"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", "--cases", dest="case_ids", action="extend", nargs="+")
    parser.add_argument("--output-root", type=Path, default=Path("reports/v2_agent_batch_20261030"))
    parser.add_argument("--memory-store", type=Path, required=True)
    parser.add_argument(
        "--confirm-case",
        action="append",
        default=[],
        help="Record prior human confirmation of the catalogue specification",
    )
    parser.add_argument("--cores", type=int, default=4)
    parser.add_argument(
        "--initialize-contact-case",
        action="append",
        default=[],
        help="Use the existing registered contact initialization on a fresh build",
    )
    parser.add_argument("--timeout-seconds", type=float, default=5400)
    args = parser.parse_args()
    if args.cores < 1 or not 0 < args.timeout_seconds <= 5400:
        parser.error("cores must be positive and per-case timeout must be in (0, 5400]")
    batch = asyncio.run(
        run_batch(
            output_root=args.output_root,
            memory_path=args.memory_store,
            case_ids=args.case_ids or ["medium-10-pos-y"],
            confirmed_cases=frozenset(args.confirm_case),
            initialize_contact_cases=frozenset(args.initialize_contact_case),
            cores=args.cores,
            timeout_seconds=args.timeout_seconds,
        )
    )
    raise SystemExit(0 if batch["success"] else 1)


if __name__ == "__main__":
    main()
