import asyncio
import fcntl
import json

import pytest

from scripts.run_v2_agent_delivery import run_batch, select_cases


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
