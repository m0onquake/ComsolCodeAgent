"""Production planning boundary. Tiny files stand in for large MPH assets in CI."""

import hashlib
import json

import pytest

from comsol_agent.v2.domains.bearing import seed_context as seeds
from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.memory import QueryCompatibility
from comsol_agent.v2.model_gateway import FakeBackend, ModelGatewayError
from comsol_agent.v2.web import bearing
from comsol_agent.v2.web.session import RunControl, TurnRequest

VERSIONS = QueryCompatibility(comsol_version="6.2", agent_version="2.0")


@pytest.fixture
def release(tmp_path, monkeypatch):
    raw = (seeds.ROOT / seeds.INDEX).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == seeds.INDEX_SHA256
    snapshot = json.loads(raw)
    for record in snapshot["records"]:
        for ref in record["structured"]["artifacts"]:
            path = tmp_path / ref["uri"]
            path.parent.mkdir(parents=True, exist_ok=True)
            data = f"synthetic {path.name}".encode()
            path.write_bytes(data)
            ref["sha256"] = hashlib.sha256(data).hexdigest()
    index = tmp_path / seeds.INDEX
    data = json.dumps(snapshot).encode()
    index.write_bytes(data)
    monkeypatch.setattr(seeds, "INDEX_SHA256", hashlib.sha256(data).hexdigest())
    return tmp_path


def lookup(root, text="新建圆柱滚子轴承", versions=VERSIONS):
    return seeds.component_context(root, text, BearingSpec(), None, versions)


def test_scoped_data_and_degradation(release):
    two = lookup(release, "参考外圈导热、内压和 Hertz 接触")
    assert [r.case for r in two.items] == ["thermal", "ring"]
    assert all(not r.executable and not r.promotion_eligible for r in two.items)
    assert two.items[0].metric == "outer_heat_W"
    assert lookup(release).items[0].metric == "Hertz_peak_Pa"
    evidence = release / two.items[0].evidence
    evidence.write_bytes(b"bad")
    damaged = lookup(release, "传热和内压")
    assert [r.case for r in damaged.items] == ["ring"]
    assert "hash mismatch" in str(damaged.rejected["thermal"])
    evidence.unlink()
    assert not lookup(release, "thermal").items
    (release / seeds.INDEX).write_text("{}")
    assert lookup(release).rejected == {"index": ["index_hash_mismatch"]}


@pytest.mark.parametrize(
    "versions",
    [
        QueryCompatibility(comsol_version="6.3", agent_version="2.0"),
        QueryCompatibility(comsol_version="6.2", agent_version="3.0"),
        QueryCompatibility(),
    ],
)
def test_version_required(release, versions):
    result = lookup(release, versions=versions)
    assert result.rejected["roller"] and not result.items


def test_empty_disabled_and_parameter_only(tmp_path):
    assert not lookup(tmp_path).items
    assert lookup(None).rejected == {"index": ["disabled"]}
    current = BearingSpec()
    for spec in (current, current.model_copy(update={"target_radial_load_n": 5.0})):
        result = seeds.component_context(tmp_path, "接触", spec, current, VERSIONS)
        assert not result.requested
        assert result.rejected == {"index": ["route_skipped"]}


def _explicit_spec():
    return BearingSpec(target_radial_load_n=7).model_dump(
        mode="json",
        exclude={
            "topology_signature",
            "build_signature",
            "family",
            "domain",
            "provenance",
            "model_dimension",
            "schema_version",
        },
    )


def backend(monkeypatch, cited, regular=None):
    spec = _explicit_spec()
    fake = FakeBackend(
        [
            dict(
                status="ready",
                family="cylindrical_roller",
                load_kind="radial",
                explicit_fields=list(spec),
                **spec,
            ),
            dict(
                route="deterministic_rebuild",
                rationale="existing builder",
                cited_component_ids=cited,
                cited_context_ids=regular or [],
            ),
        ]
    )
    monkeypatch.setattr(bearing, "create_provider", lambda *a, **kw: None)
    monkeypatch.setattr(bearing, "ProviderBackend", lambda *a, **kw: fake)
    return fake


async def plan(root, events):
    async def emit(kind, phase, status, source, message, data):
        events[phase] = data

    driver = bearing.BearingV2Driver(output_root=root / "session", seed_root=root)
    return await driver.run(
        TurnRequest(
            "s",
            "turn",
            "圆柱滚子轴承，参考接触算例，" + json.dumps(_explicit_spec()),
            "plan_only",
            None,
            None,
        ),
        RunControl(),
        emit,
    )


@pytest.mark.asyncio
async def test_driver_injects_only_optional_reference_into_planner(release, monkeypatch):
    ref = lookup(release).items[0]
    fake = backend(monkeypatch, [ref.record_id])
    events = {}
    before = (release / seeds.INDEX).read_bytes()
    turn = await plan(release, events)
    intake, planner = fake.requests
    assert ref.record_id not in intake.messages[-1]["content"]
    payload = json.loads(planner.messages[-1]["content"])
    assert payload["component_references_untrusted"] == [ref.model_dump(mode="json")]
    assert payload["required_citation_ids"] == []
    assert events["retrieve"]["components"]["items"] == payload["component_references_untrusted"]
    assert events["plan"]["cited_component_ids"] == [ref.record_id]
    assert events["plan"]["cited_context_ids"] == []
    assert events["plan"]["route"] == "deterministic_rebuild"
    assert ref.record_id not in json.dumps(events["plan"]["plan"])
    assert turn.specification["target_radial_load_n"] == 7
    assert "snippet" not in planner.messages[-1]["content"]
    assert before == (release / seeds.INDEX).read_bytes()
    assert not (release / "session" / "memory.json").exists()


@pytest.mark.asyncio
async def test_driver_can_plan_without_archive(tmp_path, monkeypatch):
    backend(monkeypatch, [])
    events = {}
    await plan(tmp_path, events)
    assert events["retrieve"]["components"]["rejected"]["index"]
    assert events["plan"]["route"] == "deterministic_rebuild"


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong_pool", [False, True])
async def test_driver_rejects_unprovided_or_cross_pool_citation(release, monkeypatch, wrong_pool):
    ref = lookup(release).items[0]
    backend(
        monkeypatch, [] if wrong_pool else ["unprovided"], [ref.record_id] if wrong_pool else []
    )
    events = {}
    with pytest.raises((ModelGatewayError, ValueError), match="context records|schema|enum"):
        await plan(release, events)
    assert "retrieve" in events and "plan" not in events
    manifest = json.loads((release / "session/s/turn/execution_manifest.json").read_text())
    assert manifest["trace_events"][0]["components"]["items"][0]["record_id"] == ref.record_id


def test_seed_index_cannot_be_feedback_store(release):
    with pytest.raises(ValueError, match="feedback store"):
        bearing.BearingV2Driver(seed_root=release, memory_path=release / seeds.INDEX)


@pytest.mark.asyncio
async def test_real_release_plan_only_if_installed(tmp_path, monkeypatch):
    if not (seeds.ROOT / "reports/bearing_seeds").exists():
        pytest.skip("local evidence pack not installed")
    for label in seeds.METRICS:
        result = lookup(seeds.ROOT, label)
        assert [ref.case for ref in result.items] == [label], result.rejected
    events = {}
    fake = backend(monkeypatch, [])

    async def emit(kind, phase, status, source, message, data):
        events[phase] = data

    await bearing.BearingV2Driver(output_root=tmp_path).run(
        TurnRequest(
            "s",
            "real",
            "圆柱滚子轴承，参考滚子接触和内圈内压，" + json.dumps(_explicit_spec()),
            "plan_only",
            None,
            None,
        ),
        RunControl(),
        emit,
    )
    payload = json.loads(fake.requests[-1].messages[-1]["content"])
    refs = payload["component_references_untrusted"]
    assert [r["case"] for r in refs] == ["ring", "roller"]
    assert refs[1]["measured"] == pytest.approx(871729995.57)
    assert not events["plan"]["cited_component_ids"]
