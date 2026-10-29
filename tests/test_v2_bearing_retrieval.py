"""Production retrieval uses current input and current artifact bytes."""

import json

from comsol_agent.v2.contracts import SourceRef
from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.domains.bearing.retrieval import (
    LocalMemoryReferences,
    retrieve_bearing_context,
)
from comsol_agent.v2.memory import (
    MemoryCompatibility,
    MemoryGovernance,
    MemoryLayer,
    MemoryProvenance,
    MemoryRecord,
    MemoryRepository,
    MemoryType,
    QueryCompatibility,
)


def query(repository, tmp_path):
    return retrieve_bearing_context(
        repository,
        run_id="new-run",
        requirement="10 rollers +Y 1N",
        requested=BearingSpec(),
        current=None,
        compatibility=QueryCompatibility(comsol_version="6.2", agent_version="2.0"),
        acceptance_mode="engineering_preview",
        references=LocalMemoryReferences(tmp_path),
    )


def test_empty_library_is_valid_non_authoritative_context(tmp_path):
    result = query(MemoryRepository(), tmp_path)
    assert not result.result.hits
    assert result.context.primary_case is None
    request = json.loads(result.result.query.text)
    assert request["acceptance_mode"] == "engineering_preview"
    assert request["specification"]["build_signature"] == BearingSpec().build_signature
    assert result.run_id == "new-run"


def test_missing_reference_is_rejected_and_active_fact_invalidated(tmp_path):
    repo = MemoryRepository()
    governance = MemoryGovernance(repo)
    record = MemoryRecord(
        id="rule",
        layer=MemoryLayer.SEMANTIC,
        type=MemoryType.API_RULE,
        summary="bearing rule",
        content_ref=str(tmp_path / "deleted.json"),
        structured={"rule": "context only"},
        provenance=MemoryProvenance(
            agent_version="2.0",
            agent_schema="1.0",
            contract_version="1.0",
            producer=SourceRef(kind="test", identifier="rule"),
        ),
        compatibility=MemoryCompatibility(domain="bearing"),
    )
    governance.ingest(record)
    governance.nominate(record.id)
    governance.activate_fact(record.id)
    result = query(repo, tmp_path)
    assert not result.result.hits
    assert "artifact missing" in result.result.rejected[0].reasons[0]
    assert repo.require("rule").status.value == "needs_revalidation"
