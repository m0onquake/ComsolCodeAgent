from types import SimpleNamespace

import pytest

from comsol_agent.v2.contracts import GoalSpec
from comsol_agent.v2.domains.bearing import BearingSpec, BearingWorkflowTool, bearing_extensions
from comsol_agent.v2.domains.bearing.agent_path import agent_path_extensions
from comsol_agent.v2.domains.bearing.planner import PlannedRoute, _execution_plan
from comsol_agent.v2.extensions import RegistryToolExecutor
from comsol_agent.v2.kernel import AgentKernel
from comsol_agent.v2.web.bearing import _registry


@pytest.mark.asyncio
async def test_delivery_dag_static_failure_stops_before_comsol():
    registry = _registry("6.2")
    extensions = agent_path_extensions()
    for extension in [*bearing_extensions(), *extensions, BearingWorkflowTool(SimpleNamespace())]:
        await registry.register(extension)
    async with registry.snapshot() as snapshot:
        for extension in extensions:
            extension.bind_snapshot(snapshot)
        goal = GoalSpec(objective="typed parameter patch")
        current = BearingSpec()
        requested = current.model_copy(update={"target_radial_load_n": 1.0})
        plan = _execution_plan(goal, requested, current, PlannedRoute.PARAMETER_OVERRIDE, snapshot)
        assert [step.action.tool for step in plan.steps] == list(extensions[1].steps())
        manifest = await AgentKernel(RegistryToolExecutor(snapshot)).run(goal, plan)
        assert manifest.status.value == "failed"
        assert len(manifest.action_records) == 1
        assert manifest.action_records[0].observation.success is False
