"""Bearing-owned axial geometry policy and post-build COMSOL hard gate."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from comsol_agent.v2.contracts.models import ContractModel

CAGE_AXIAL_POLICY_ID = "bearing.cage-axial-layout"
CAGE_AXIAL_POLICY_VERSION = "1.0.0"
MINIMUM_CAGE_END_RING_MM = 0.1


class GeometryRequirementIssue(ContractModel):
    code: str
    message: str
    fields: tuple[str, ...]
    suggested_changes: tuple[str, ...] = ()
    requires_user_confirmation: bool = True


class CageAxialLayout(ContractModel):
    cage_width_mm: float
    pocket_length_mm: float
    end_ring_width_mm: float
    policy_id: str = CAGE_AXIAL_POLICY_ID
    policy_version: str = CAGE_AXIAL_POLICY_VERSION


class GeometryRequirementAssessment(ContractModel):
    passed: bool
    layout: CageAxialLayout
    issues: tuple[GeometryRequirementIssue, ...] = ()

    def confirmation_questions(self) -> list[str]:
        return [
            f"{issue.message}。建议：{'；'.join(issue.suggested_changes)}。是否确认修改后重新建模？"
            for issue in self.issues
        ]


class BuiltGeometryCheck(ContractModel):
    name: str
    passed: bool
    actual: Any = None
    expected: Any = None


class BuiltGeometryAudit(ContractModel):
    passed: bool
    checks: tuple[BuiltGeometryCheck, ...] = Field(min_length=1)
    errors: tuple[str, ...] = ()
    contract: str = "bearing.geometry-built-hard-gate@1.0.0"


class BuiltGeometryContractError(RuntimeError):
    """Raised before solve when the realized COMSOL topology violates the contract."""

    def __init__(self, audit: BuiltGeometryAudit):
        self.audit = audit
        super().__init__(
            "bearing built-geometry hard gate failed: " + ", ".join(audit.errors)
        )


def assess_cage_axial_layout(
    *,
    bearing_width_mm: float,
    roller_length_mm: float,
    cage_to_ring_axial_clearance_mm: float,
    cage_pocket_axial_clearance_mm: float,
) -> GeometryRequirementAssessment:
    """Derive a centered cage/pocket layout and report actionable conflicts."""
    cage_width = bearing_width_mm - 2 * cage_to_ring_axial_clearance_mm
    pocket_length = roller_length_mm + 2 * cage_pocket_axial_clearance_mm
    end_ring = (cage_width - pocket_length) / 2
    layout = CageAxialLayout(
        cage_width_mm=cage_width,
        pocket_length_mm=pocket_length,
        end_ring_width_mm=end_ring,
    )
    issues: list[GeometryRequirementIssue] = []
    if cage_width <= 0:
        issues.append(
            GeometryRequirementIssue(
                code="CAGE_OUTSIDE_BEARING_ENVELOPE",
                message="保持架与轴承端面间隙使可用保持架宽度非正",
                fields=("bearing_width_mm", "cage_to_ring_axial_clearance_mm"),
                suggested_changes=(
                    "增大 bearing_width_mm",
                    "减小 cage_to_ring_axial_clearance_mm",
                ),
            )
        )
    if end_ring < MINIMUM_CAGE_END_RING_MM:
        minimum_bearing_width = (
            2 * cage_to_ring_axial_clearance_mm
            + roller_length_mm
            + 2 * cage_pocket_axial_clearance_mm
            + 2 * MINIMUM_CAGE_END_RING_MM
        )
        maximum_roller_length = (
            bearing_width_mm
            - 2 * cage_to_ring_axial_clearance_mm
            - 2 * cage_pocket_axial_clearance_mm
            - 2 * MINIMUM_CAGE_END_RING_MM
        )
        issues.append(
            GeometryRequirementIssue(
                code="CAGE_END_RING_DISCONNECTED",
                message=(
                    f"保持架端环仅 {end_ring:.6g} mm，小于连通性硬下限 "
                    f"{MINIMUM_CAGE_END_RING_MM:.6g} mm"
                ),
                fields=(
                    "bearing_width_mm",
                    "roller_length_mm",
                    "cage_to_ring_axial_clearance_mm",
                    "cage_pocket_axial_clearance_mm",
                ),
                suggested_changes=(
                    f"将 bearing_width_mm 增大到至少 {minimum_bearing_width:.6g}",
                    f"将 roller_length_mm 减小到至多 {maximum_roller_length:.6g}",
                    "或经用户确认后减小轴向间隙",
                ),
            )
        )
    return GeometryRequirementAssessment(
        passed=not issues,
        layout=layout,
        issues=tuple(issues),
    )


def audit_built_geometry(java: Any, spec: Any) -> BuiltGeometryAudit:
    """Inspect the realized COMSOL geometry after ``geom.run`` and fail closed."""
    comp = java.component("comp1")

    def entity_count(tag: str) -> int | str:
        try:
            return len(list(comp.selection(tag).entities()))
        except Exception as error:
            return f"unreadable selection {tag}: {error}"

    inner_ring_count = entity_count("geom1_inner_ring_dom")
    outer_ring_count = entity_count("geom1_outer_ring_dom")
    cage_count = entity_count("geom1_cage_dom")

    checks: list[BuiltGeometryCheck] = [
        BuiltGeometryCheck(
            name="inner_ring_single_domain",
            passed=inner_ring_count == 1,
            actual=inner_ring_count,
            expected=1,
        ),
        BuiltGeometryCheck(
            name="outer_ring_single_domain",
            passed=outer_ring_count == 1,
            actual=outer_ring_count,
            expected=1,
        ),
        BuiltGeometryCheck(
            name="cage_single_connected_domain",
            passed=cage_count == 1,
            actual=cage_count,
            expected=1,
        ),
    ]
    roller_counts = tuple(
        entity_count(f"geom1_roller_partition_{index}_dom")
        for index in range(1, spec.roller_count + 1)
    )
    checks.append(
        BuiltGeometryCheck(
            name="roller_partition_domain_count",
            passed=all(count == 2 for count in roller_counts),
            actual=roller_counts,
            expected=tuple(2 for _ in roller_counts),
        )
    )
    try:
        pair_tags: tuple[str, ...] | str = tuple(
            str(tag) for tag in comp.pair().tags()
        )
    except Exception as error:
        pair_tags = f"unreadable pair registry: {error}"
    expected_pairs = ("cp_all_rollers_inner", "cp_all_rollers_outer")
    checks.append(
        BuiltGeometryCheck(
            name="declared_contact_pairs_only",
            passed=isinstance(pair_tags, tuple)
            and set(pair_tags) == set(expected_pairs),
            actual=pair_tags,
            expected=expected_pairs,
        )
    )
    try:
        solid = comp.physics("solid")
        solid_feature_tags: tuple[str, ...] | str = tuple(
            str(tag) for tag in solid.feature().tags()
        )
    except Exception as error:
        solid_feature_tags = f"unreadable solid feature registry: {error}"
    automatic_contacts: tuple[dict[str, Any], ...] | str
    if isinstance(solid_feature_tags, tuple):
        inspected: list[dict[str, Any]] = []
        for tag in solid_feature_tags:
            if not tag.startswith("dcnt"):
                continue
            try:
                feature = solid.feature(tag)
                entities = tuple(int(value) for value in feature.selection().entities())
                try:
                    pairs = str(feature.getString("pairs")).strip("[] ")
                except Exception:
                    pairs = ""
                inspected.append(
                    {"tag": tag, "entities": entities, "pairs": pairs}
                )
            except Exception as error:
                inspected.append({"tag": tag, "inspection_error": str(error)})
        automatic_contacts = tuple(inspected)
    else:
        automatic_contacts = solid_feature_tags
    automatic_contacts_empty = isinstance(automatic_contacts, tuple) and all(
        not item.get("entities")
        and not item.get("pairs")
        and not item.get("inspection_error")
        for item in automatic_contacts
    )
    checks.append(
        BuiltGeometryCheck(
            name="no_bound_automatic_solid_contact",
            passed=automatic_contacts_empty,
            actual=automatic_contacts,
            expected="every dcnt* feature has empty entities and pairs",
        )
    )
    layout = assess_cage_axial_layout(
        bearing_width_mm=spec.bearing_width_mm,
        roller_length_mm=spec.roller_length_mm,
        cage_to_ring_axial_clearance_mm=spec.cage_to_ring_axial_clearance_mm,
        cage_pocket_axial_clearance_mm=spec.cage_pocket_axial_clearance_mm,
    )
    checks.extend(
        [
            BuiltGeometryCheck(
                name="cage_within_bearing_envelope",
                passed=0 < layout.layout.cage_width_mm <= spec.bearing_width_mm,
                actual=layout.layout.cage_width_mm,
                expected=f"(0, {spec.bearing_width_mm}] mm",
            ),
            BuiltGeometryCheck(
                name="cage_end_ring_connected",
                passed=layout.layout.end_ring_width_mm >= MINIMUM_CAGE_END_RING_MM,
                actual=layout.layout.end_ring_width_mm,
                expected=f">= {MINIMUM_CAGE_END_RING_MM} mm",
            ),
        ]
    )
    errors = tuple(check.name for check in checks if not check.passed)
    return BuiltGeometryAudit(passed=not errors, checks=tuple(checks), errors=errors)
