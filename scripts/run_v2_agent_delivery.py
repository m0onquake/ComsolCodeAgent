"""Fresh catalogue case through the production natural-language Agent entry."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from comsol_agent.v2.web import BearingV2Driver, JsonSessionStore, V2SessionManager


async def run(output_root: Path) -> bool:
    cases = json.loads(Path("docs/v2/model_cases.json").read_text())["cases"]
    case = next(item for item in cases if item["id"] == "medium-10-pos-y")
    requirement = (
        "Create a 3D single-row cylindrical roller bearing. Use exactly these parameters, "
        "with mm for all geometry and mesh values, N for load, degrees for phase: "
        + json.dumps(case["specification"], ensure_ascii=False)
        + ". Deliver an engineering preview with target stress, displacement, "
        "native plot and solved MPH."
    )
    driver = BearingV2Driver(
        output_root=output_root,
        cores=4,
        timeout_seconds=5400,
        initialize_contact=True,
    )
    manager = V2SessionManager(driver, store=JsonSessionStore(output_root / "sessions"))
    created = await manager.create(requirement)
    session_id = created["session_id"]
    print(f"session_id={session_id}", flush=True)
    events = []
    async for event in manager.events(session_id):
        events.append(event.model_dump(mode="json"))
        print(f"{event.kind.value} {event.phase} {event.status}: {event.message}", flush=True)
    final = manager.snapshot(session_id)
    parsed = final.get("specification") or {}
    matches = all(parsed.get(key) == value for key, value in case["specification"].items())
    evidence = {
        "case_id": case["id"],
        "session_id": session_id,
        "requirement": requirement,
        "specification_matches": matches,
        "snapshot": final,
        "events": events,
        "success": final["verification_level"] == "engineering_preview_accepted" and matches,
    }
    target = output_root / session_id / "agent_delivery.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2))
    print(f"evidence={target}", flush=True)
    return evidence["success"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-root", type=Path, default=Path("reports/v2_agent_delivery_20261030")
    )
    arguments = parser.parse_args()
    raise SystemExit(0 if asyncio.run(run(arguments.output_root.resolve())) else 1)
