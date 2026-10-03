"""Permission-neutral workflow instructions for the bearing plugin."""

from __future__ import annotations

from typing import Any


class BearingSkill:
    async def instructions(self, context: Any) -> str:
        return """# Build cylindrical roller bearing (V2)

1. Parse and validate `BearingSpec`; preserve explicit units and provenance.
2. Derive the centered cage width and pocket length from the versioned axial
   clearances. If the cage cannot remain inside the bearing as one connected
   domain, stop, show typed parameter-change suggestions, and request user
   confirmation; never silently alter the requested geometry.
3. Compare against the prior spec with `bearing.change-set.classify`.
4. If the route is `parameter_override`, restore the compatible B checkpoint,
   apply only typed parameters, run direction-aware load continuation, and audit.
5. If only roller count changes, run the registered deterministic builder; never
   ask an LLM to rewrite the full model.
6. Execute A geometry, B selections/contact/physics/mesh, C solve continuation,
   and D result audits as separate gates. Default engineering preview acceptance
   uses a finite approximate target stress and matching native plot; strict force
   balance remains a separate report and does not block preview delivery.
7. B must hard-fail on a split cage, unexpected solid domains, undeclared assembly
   pairs, or automatic contact features. A failed selection/contact gate stops
   before solve. Non-convergence may use a bounded Solver Strategy but may not
   change geometry or audit thresholds.
8. Promote evidence only after the target load step, force balance, stability,
   loaded-zone direction, native plot, solved MPH, hashes and provenance pass.
   Engineering preview acceptance is never sufficient for verified memory.

This Skill grants no permissions. COMSOL writes/solve authority comes only from
the registered MCP tools and their pinned extension snapshot.
"""
