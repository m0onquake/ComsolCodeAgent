import asyncio
import fcntl
import json

import pytest

from scripts.run_v2_agent_delivery import delivery_checks, run_batch, select_cases


@pytest.mark.parametrize("ids", [["unknown"], ["medium-10-pos-y", "medium-10-pos-y"]])
def test_invalid_selection_is_rejected_before_execution(ids):
    with pytest.raises(ValueError):
        select_cases(ids)


@pytest.mark.asyncio
async def test_serial_batch_continues_after_failure_and_blocks_unconfirmed_case(tmp_path):
    calls, active = [], 0
    memory = tmp_path / "shared.json"

    async def deliver(case, **kwargs):
        nonlocal active
        active += 1
        assert active == 1
        assert kwargs["memory_path"] == memory
        calls.append(case["id"])
        await asyncio.sleep(0)
        active -= 1
        return {"case_id": case["id"], "success": case["id"] == "small-8-pos-y"}

    batch = await run_batch(
        output_root=tmp_path / "runs",
        memory_path=memory,
        case_ids=["medium-10-neg-x", "small-8-pos-y", "baseline-12-candidate"],
        deliver=deliver,
    )
    assert calls == ["medium-10-neg-x", "small-8-pos-y"]
    assert batch["cases"][-1]["status"] == "awaiting_specification_confirmation"
    assert batch["success"] is False
    saved = json.loads((tmp_path / "runs" / batch["batch_id"] / "batch_summary.json").read_text())
    assert saved == batch


@pytest.mark.asyncio
async def test_confirmed_case_and_entrypoint_failure_have_persistent_summary(tmp_path):
    async def deliver(case, **kwargs):
        raise RuntimeError("preserved original error")

    batch = await run_batch(
        output_root=tmp_path,
        memory_path=tmp_path / "shared.json",
        case_ids=["baseline-12-candidate"],
        confirmed_cases=frozenset({"baseline-12-candidate"}),
        deliver=deliver,
    )
    assert batch["cases"][0]["message"] == "preserved original error"
    assert (
        tmp_path / batch["batch_id"] / "baseline-12-candidate/entrypoint_failure.json"
    ).is_file()


@pytest.mark.asyncio
async def test_shared_store_excludes_concurrent_invocations(tmp_path):
    memory = tmp_path / "shared.json"
    with memory.with_suffix(".delivery.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(RuntimeError, match="another delivery"):
            await run_batch(output_root=tmp_path, memory_path=memory, case_ids=["medium-10-neg-x"])


def test_lifecycle_alone_cannot_replace_finite_target_results():
    case = select_cases(["medium-10-neg-x"])[0]
    checks, _ = delivery_checks(case, {"verification_level": "engineering_preview_accepted"}, [])
    assert checks["finite_target_results"] is False
    assert not all(checks.values())


def test_target_comparison_uses_existing_audit_precision():
    case = select_cases(["baseline-12-candidate"])[0]
    result = {
        "selected_parameter_value_n": float(f"{case['specification']['target_radial_load_n']:.15g}")
    }
    events = [
        {
            "kind": "audit",
            "phase": "D",
            "status": "passed",
            "data": {"kind": "bearing_strict_physics", "evidence": {"result_evidence": result}},
        }
    ]
    checks, _ = delivery_checks(case, {}, events)
    assert checks["target_step"] is True
    result["selected_parameter_value_n"] = 1.0
    assert delivery_checks(case, {}, events)[0]["target_step"] is False


@pytest.mark.asyncio
async def test_unconfirmed_termination_stops_remaining_cases(tmp_path):
    called = []

    async def deliver(case, **kwargs):
        called.append(case["id"])
        return {
            "case_id": case["id"],
            "success": False,
            "failure": {"termination_confirmed": False},
        }

    batch = await run_batch(
        output_root=tmp_path,
        memory_path=tmp_path / "memory.json",
        case_ids=["medium-10-neg-x", "small-8-pos-y"],
        deliver=deliver,
    )
    assert called == ["medium-10-neg-x"]
    assert batch["stopped_reason"] == "unconfirmed_worker_termination"


@pytest.mark.asyncio
async def test_explicit_initialization_preserves_confirmed_physical_specification(tmp_path):
    original = select_cases(["baseline-12-candidate"])[0]

    async def deliver(case, **kwargs):
        assert case["initialize_contact"] is True
        assert case["specification"] == original["specification"]
        assert kwargs["timeout_seconds"] == 4300
        return {"case_id": case["id"], "success": True}

    batch = await run_batch(
        output_root=tmp_path,
        memory_path=tmp_path / "memory.json",
        case_ids=["baseline-12-candidate"],
        confirmed_cases=frozenset({"baseline-12-candidate"}),
        initialize_contact_cases=frozenset({"baseline-12-candidate"}),
        timeout_seconds=4300,
        deliver=deliver,
    )
    assert batch["initialize_contact_cases"] == ["baseline-12-candidate"]
    assert batch["success"] is True
