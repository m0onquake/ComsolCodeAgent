"""Registry-resolved delivery DAG adapting the existing A–D workflow."""

from __future__ import annotations

from comsol_agent.v2.contracts import Observation, SourceRef
from comsol_agent.v2.extensions import ExtensionKind, ResolutionContext

from .models import classify_changes
from .workflow import BearingWorkflowRequest, BearingWorkflowTool

STATIC_CAPABILITY = "bearing.agent.static-validate"


class BearingStaticGate(BearingWorkflowTool):
    """An actual pre-execution gate, represented by a Kernel Action."""

    output_schema = {"type": "object"}

    def __init__(self):
        super().__init__(None)
        self.manifest = self.manifest.model_copy(
            update={
                "id": "bearing.agent.static-gate",
                "capabilities": [STATIC_CAPABILITY],
                "permissions": self.manifest.permissions.model_copy(update={"comsol": "none"}),
            }
        )

    async def execute(self, action, cancellation):
        cancellation.raise_if_cancelled()
        request = BearingWorkflowRequest.model_validate(action.arguments)
        if self.snapshot is None:
            raise ValueError("static gate requires a pinned registry snapshot")
        for pin in request.bindings:
            providers = self.snapshot.resolve(
                pin.extension_kind,
                pin.capability,
                ResolutionContext(selected_extension_id=pin.extension_id),
            )
            if len(providers) != 1 or providers[0].manifest.version != pin.extension_version:
                raise ValueError("static gate: stale capability pin")
        if request.route == "parameter_override":
            if not request.previous or not request.resume_checkpoint:
                raise ValueError("parameter route requires previous input and B checkpoint")
            if classify_changes(request.previous, request.requested).route.value != request.route:
                raise ValueError("parameter route does not match typed change classification")
        return Observation(
            action_id=action.action_id,
            success=True,
            status="passed",
            stage="static_validate",
            data={
                "run_id": request.run_id,
                "node": "static_validate",
                "accepted": True,
                "topology_signature": request.requested.topology_signature,
                "build_signature": request.requested.build_signature,
            },
            source=SourceRef(kind="function", identifier=self.manifest.id, version="1.0.0"),
        )

    def bind_snapshot(self, snapshot):
        self.snapshot = snapshot


class BearingDeliveryPath(BearingStaticGate):
    """Declarative path: nodes reference capability IDs, never Python classes."""

    def __init__(self):
        super().__init__()
        self.manifest = self.manifest.model_copy(
            update={
                "id": "bearing.agent.delivery-path",
                "kind": ExtensionKind.DETERMINISTIC_PATH,
                "capabilities": ["bearing.agent.delivery"],
                "metadata": {
                    "domain": "bearing",
                    "dag": {
                        "nodes": [
                            {
                                "id": "static_validate",
                                "capability": STATIC_CAPABILITY,
                                "depends_on": [],
                                "inputs": ["spec", "bindings"],
                                "outputs": ["static_observation"],
                                "budget_actions": 1,
                                "rollback": "no_model_mutation",
                                "gate": "schema_and_registry",
                            },
                            {
                                "id": "execute_A_D",
                                "capability": "bearing.workflow.execute",
                                "depends_on": ["static_validate"],
                                "inputs": ["spec", "bindings"],
                                "outputs": ["runtime", "audits", "artifacts"],
                                "budget_actions": 1,
                                "rollback": "runtime_checkpoint",
                                "gate": "selected_acceptance",
                            },
                        ],
                        "preconditions": ["supported_spec", "pinned_registry"],
                    },
                },
            }
        )

    def preconditions(self, context):
        return ("supported_spec", "pinned_registry")

    def steps(self):
        return (STATIC_CAPABILITY, "bearing.workflow.execute")

    def rollback(self):
        return {"checkpoint": "runtime_checkpoint"}

    def acceptance(self):
        return ("selected_acceptance", "artifacts_present")


def agent_path_extensions():
    return [BearingStaticGate(), BearingDeliveryPath()]
