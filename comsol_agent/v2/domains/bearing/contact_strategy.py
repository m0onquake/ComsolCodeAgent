"""Manifest-backed bounded recovery for nonlinear bearing contact solves."""

from __future__ import annotations

import math
from typing import Any

from comsol_agent.v2.contracts import Observation
from comsol_agent.v2.extensions import (
    ExtensionManifest,
    HealthReport,
    HealthStatus,
    ResolutionContext,
)
from comsol_agent.v2.repair import (
    AffectedScope,
    DiagnosticService,
    ErrorCode,
    RepairCandidate,
    RepairKind,
    SolverStrategyContract,
)

from .models import BearingSpec, LoadDirection
from .solver import apply_solver_relative_tolerance


class BearingContactNonconvergenceStrategy:
    """Propose and apply a three-step, solver-only contact recovery ladder."""

    def __init__(self, manifest: ExtensionManifest) -> None:
        self.manifest = manifest
        self.solver_contract = SolverStrategyContract.model_validate(
            manifest.solver_strategy_contract
        )
        self.active = False
        self._proposal_counts: dict[str, int] = {}

    async def activate(self) -> None:
        self.active = True

    async def deactivate(self) -> None:
        self.active = False

    async def health(self) -> HealthReport:
        return HealthReport(
            extension_id=self.manifest.id,
            status=HealthStatus.HEALTHY if self.active else HealthStatus.DISABLED,
        )

    def supports(self, context: ResolutionContext) -> bool:
        signature = context.signature
        code = signature.get("error_code") or (
            signature.get("failure") or {}
        ).get("code")
        return context.domain in {None, "bearing"} and code in {
            None,
            ErrorCode.NON_CONVERGENCE,
            ErrorCode.NON_CONVERGENCE.value,
        }

    def matches(self, observation: Observation, context: ResolutionContext) -> bool:
        failure = observation.data.get("failure") or {}
        return failure.get("code") == ErrorCode.NON_CONVERGENCE.value

    async def propose(self, observation: Observation) -> RepairCandidate:
        diagnosis = DiagnosticService().from_observation(observation)
        attempt = self._proposal_counts.get(observation.observation_id, 0) + 1
        self._proposal_counts[observation.observation_id] = attempt
        acceptance_mode = str(observation.data.get("acceptance_mode", "engineering_preview"))
        payloads = {
            1: {
                "attempt": 1,
                "micro_preload": True,
                "adaptive_force_from_reaction": True,
                "refinement": 2,
                "solver_profile": "preload_then_force",
            },
            2: {
                "attempt": 2,
                "micro_preload": False,
                "adaptive_force_from_reaction": False,
                "refinement": 1,
                "solver_profile": "reduced_load_step",
            },
            3: {
                "attempt": 3,
                "micro_preload": False,
                "adaptive_force_from_reaction": False,
                "refinement": 2,
                "solver_profile": "damped_direct_fallback",
                "mesh_coarsening_factor": 1.25,
            },
        }
        payload = payloads[min(attempt, 3)]
        payload["acceptance_mode"] = acceptance_mode
        payload["forbidden_mutations"] = [
            "target_load",
            "geometry",
            "material",
            "contact_pairs",
            "result_values",
            "audit_thresholds",
        ]
        return RepairCandidate(
            kind=RepairKind.SOLVER_STRATEGY,
            observation_id=diagnosis.evidence[0].observation_id,
            diagnosis_fingerprint=diagnosis.fingerprint,
            scope=AffectedScope(
                kind="solver",
                targets=(
                    "initialization",
                    "stabilization",
                    "continuation",
                    "linear_solver",
                    "nonlinear_solver",
                    "contact_penalty",
                    "damping",
                    "mesh",
                ),
            ),
            permissions=frozenset({"comsol:solve"}),
            verifier="bearing.selected-acceptance.verify",
            payload=payload,
            provenance=f"{self.manifest.id}@{self.manifest.version}",
            required_gates=frozenset({"solve", "selected_acceptance_gate"}),
        )

    async def verify(self, observation: Observation) -> bool:
        gates = observation.data.get("gates", {})
        return bool(
            observation.success
            and gates.get("solve") is True
            and gates.get("selected_acceptance_gate") is True
        )

    def execute_model(self, handle: Any, specification: dict[str, Any]) -> dict[str, Any]:
        """Apply only the contract-approved initialization/solver/mesh controls."""
        spec = BearingSpec.model_validate(specification["spec"])
        attempt = int(specification["attempt"])
        if attempt not in {1, 2, 3}:
            raise ValueError("contact recovery attempt must be between one and three")
        acceptance_mode = specification.get("acceptance_mode", "engineering_preview")
        evidence: dict[str, Any] = {
            "attempt": attempt,
            "acceptance_mode": acceptance_mode,
            "protected_target_load_n": spec.target_radial_load_n,
            "mutations": [],
            "initialization_solve_count": 0,
            "refinement": int(specification.get("refinement", max(0, attempt - 1))),
        }
        if attempt == 1:
            evidence["initialization_tolerance_bindings"] = list(
                apply_solver_relative_tolerance(
                    handle.mph_model.java, spec.solver_relative_tolerance, solution_tag="sol1"
                )
            )
            evidence.update(self._micro_preload(handle, spec))
        elif attempt == 3:
            evidence["solver_adjustments"] = self._stabilize_solver(handle)
            if acceptance_mode == "engineering_preview":
                factor = float(specification.get("mesh_coarsening_factor", 1.0))
                evidence["mesh_adjustment"] = (
                    self._coarsen_preview_mesh(handle, spec, factor=factor)
                    if factor > 1.0
                    else {
                        "status": "not_required",
                        "factor": 1.0,
                        "bounded_max_factor": 1.25,
                        "reason": "preserve converged C-checkpoint discretization",
                    }
                )
        evidence["solver_relative_tolerance_bindings"] = list(
            apply_solver_relative_tolerance(
                handle.mph_model.java, spec.solver_relative_tolerance, solution_tag="sol1"
            )
        )
        evidence["continuation_options"] = {
            "seed_previous_solution": bool(
                self.solver_contract.initialization.get("explicit_progress_seed", False)
            ),
            "initialization_seed_available": evidence["initialization_solve_count"] > 0,
        }
        if attempt >= 2 and specification.get("failed_point_n") is not None:
            evidence["continuation_options"].update({
                "failure_interval_upper_n": specification["failed_point_n"],
                "failure_interval_substeps": int(
                    self.solver_contract.continuation.get("failure_interval_substeps", 4)
                ),
            })
        handle.is_modified = True
        return evidence

    @staticmethod
    def _micro_preload(handle: Any, spec: BearingSpec) -> dict[str, Any]:
        java = handle.mph_model.java
        solid = java.component("comp1").physics("solid")
        load = solid.feature("load_inner_bore")
        preload = solid.feature("preload_inner_radial")
        guidance = solid.feature("spring_inner_ring_guidance")
        stat = java.study("std1").feature("stat")
        # Keep the initialization reaction close to the first difficult force
        # interval.  A larger displacement can create a valid preload solution
        # whose equivalent reaction is too far above the last force checkpoint,
        # making the control-mode transfer itself the next discontinuity.
        displacement_um = min(0.01, max(0.0005, spec.roller_diameter_mm * 0.0002))
        load_axis = (
            0
            if spec.load_direction
            in {LoadDirection.POSITIVE_X, LoadDirection.NEGATIVE_X}
            else 1
        )
        guidance_values = ["1e6[N/m^3]", "1e6[N/m^3]", "1e6[N/m^3]"]
        guidance_values[load_axis] = "1e4[N/m^3]"
        guidance.set("kPerArea", guidance_values)
        handle.mph_model.parameter(
            "inner_radial_displacement", f"{displacement_um:.12g}[um]"
        )
        load.active(False)
        preload.active(True)
        stat.set("useparam", "off")
        handle.mph_model.solve()
        reaction_n, expression = _initialization_reaction(handle, spec)
        preload.active(False)
        load.active(True)
        stat.set("useparam", "on")
        adaptive_start_n = min(
            spec.target_radial_load_n,
            max(
                spec.target_radial_load_n * 0.001,
                reaction_n,
            ),
        )
        return {
            "initialization_solve_count": 1,
            "micro_preload_displacement_um": displacement_um,
            "initialization_reaction_n": reaction_n,
            "reaction_expression": expression,
            "adaptive_start_n": adaptive_start_n,
            "orthogonal_guidance_n_per_m3": 1.0e6,
            "loaded_axis_guidance_n_per_m3": 1.0e4,
            "mutations": [
                "spring_inner_ring_guidance.kPerArea",
                "preload_inner_radial.active",
                "load_inner_bore.active",
                "inner_radial_displacement",
                "study.stat.useparam",
            ],
        }

    @staticmethod
    def _stabilize_solver(handle: Any) -> list[dict[str, Any]]:
        java = handle.mph_model.java
        changes: list[dict[str, Any]] = []
        for solution_tag in [str(value) for value in list(java.sol().tags())]:
            if solution_tag == "v2_progress_seed":
                continue
            stationary = java.sol(solution_tag).feature("s1")
            children = [str(value) for value in list(stationary.feature().tags())]
            if "se1" in children:
                segregated = stationary.feature("se1")
                for property_name, value in (
                    ("maxsegiter", "100"),
                    ("ntolfact", "1"),
                ):
                    try:
                        segregated.set(property_name, value)
                        changes.append(
                            {
                                "solution_tag": solution_tag,
                                "feature_tag": "s1/se1",
                                "property": property_name,
                                "value": value,
                                "actual": str(segregated.getString(property_name)),
                                "status": "applied",
                            }
                        )
                    except Exception as error:
                        changes.append(
                            {
                                "solution_tag": solution_tag,
                                "feature_tag": "s1/se1",
                                "property": property_name,
                                "value": value,
                                "status": "unsupported",
                                "error": str(error),
                            }
                        )
            if "d1" in children:
                direct = stationary.feature("d1")
                try:
                    direct.set("linsolver", "pardiso")
                    changes.append(
                        {
                            "solution_tag": solution_tag,
                            "feature_tag": "s1/d1",
                            "property": "linsolver",
                            "value": "pardiso",
                            "actual": str(direct.getString("linsolver")),
                            "status": "applied",
                        }
                    )
                except Exception as error:
                    changes.append(
                        {
                            "solution_tag": solution_tag,
                            "feature_tag": "s1/d1",
                            "property": "linsolver",
                            "value": "pardiso",
                            "status": "unsupported",
                            "error": str(error),
                        }
                    )
        return changes

    @staticmethod
    def _coarsen_preview_mesh(
        handle: Any, spec: BearingSpec, *, factor: float
    ) -> dict[str, Any]:
        if not 1.0 <= factor <= 1.25:
            raise ValueError("preview mesh coarsening factor exceeds the contract")
        bulk = spec.mesh_bulk_size_mm * factor
        contact = spec.mesh_contact_size_mm * factor
        handle.mph_model.parameter("mesh_bulk_size", f"{bulk:.12g}[mm]")
        handle.mph_model.parameter("mesh_contact_size", f"{contact:.12g}[mm]")
        handle.mph_model.mesh()
        return {
            "status": "applied",
            "factor": factor,
            "requested_bulk_mm": spec.mesh_bulk_size_mm,
            "requested_contact_mm": spec.mesh_contact_size_mm,
            "actual_bulk_mm": bulk,
            "actual_contact_mm": contact,
            "bounded": True,
        }


def _initialization_reaction(handle: Any, spec: BearingSpec) -> tuple[float, str]:
    java = handle.mph_model.java
    numerical = java.result().numerical()
    tag = "p0_preload_reaction"
    expression = (
        "solid.RFx"
        if spec.load_direction in {LoadDirection.POSITIVE_X, LoadDirection.NEGATIVE_X}
        else "solid.RFy"
    )
    try:
        if tag in [str(value) for value in list(numerical.tags())]:
            numerical.remove(tag)
        numerical.create(tag, "IntSurface")
        evaluation = java.result().numerical(tag)
        evaluation.selection().named("sel_inner_bore_load_surface")
        evaluation.set("expr", expression)
        dataset_tags = [str(value) for value in list(java.result().dataset().tags())]
        if dataset_tags:
            evaluation.set("data", dataset_tags[-1])
        raw = evaluation.getReal()
    except Exception as error:
        raise RuntimeError(f"cannot evaluate preload reaction integral: {error}") from error
    finally:
        try:
            numerical.remove(tag)
        except Exception:
            pass
    values = raw.tolist() if hasattr(raw, "tolist") else raw
    flattened = _flatten_numbers(values)
    reaction = max((abs(value) for value in flattened if math.isfinite(value)), default=0.0)
    if reaction <= 0:
        raise RuntimeError("micro-preload reaction is not finite and positive")
    return reaction, f"IntSurface(sel_inner_bore_load_surface, {expression})"


def _flatten_numbers(value: Any) -> list[float]:
    if isinstance(value, (list, tuple)):
        result: list[float] = []
        for item in value:
            result.extend(_flatten_numbers(item))
        return result
    if isinstance(value, complex):
        return [float(value.real)]
    try:
        return [float(value)]
    except (TypeError, ValueError):
        try:
            items = list(value)
        except (TypeError, ValueError):
            return []
        result: list[float] = []
        for item in items:
            result.extend(_flatten_numbers(item))
        return result


def contact_nonconvergence_extension(
    *, manifest: ExtensionManifest, config: dict[str, Any]
) -> BearingContactNonconvergenceStrategy:
    return BearingContactNonconvergenceStrategy(manifest)
