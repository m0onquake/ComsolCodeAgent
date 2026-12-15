"""Local evidence for bearing requirements, independent of model defaults."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from enum import StrEnum
from typing import Literal

from pydantic import Field

from comsol_agent.v2.contracts.models import ContractModel

from .models import BearingSpec

BUILD = "bearing.cylindrical-roller.build"
PARAMETER = "bearing.parameter-override"
STRICT = "strict_verified"
PREVIEW = "engineering_preview"
AUDITORS = {STRICT: "bearing.physics.audit", PREVIEW: "bearing.engineering-preview.audit"}


class ValueOrigin(StrEnum):
    EXPLICIT = "explicit"
    INHERITED = "inherited"
    DEFAULT = "default"
    DERIVED = "derived"


class CoverageStatus(StrEnum):
    COVERED = "covered"
    REFERENCE = "reference"
    CLARIFICATION = "clarification"
    UNSUPPORTED = "unsupported"


class RequirementRecord(ContractModel):
    original: str | None = None
    utterance_index: int | None = None
    start: int | None = None
    end: int | None = None
    value: str | float | None = None
    unit: str | None = None
    canonical_unit: str | None = None
    source: ValueOrigin = ValueOrigin.EXPLICIT
    target_field: str
    capability: str
    status: CoverageStatus = CoverageStatus.COVERED
    reason: str


class RequirementCoverage(ContractModel):
    schema_version: Literal["bearing-requirement-coverage/1"] = "bearing-requirement-coverage/1"
    records: list[RequirementRecord] = Field(default_factory=list)

    @property
    def issues(self) -> list[RequirementRecord]:
        return [
            record
            for record in self.records
            if record.status in {CoverageStatus.UNSUPPORTED, CoverageStatus.CLARIFICATION}
        ]


# Field keys also match the JSON vocabulary used by the batch and CLI inputs.
_LENGTH_FIELDS = {
    "inner_diameter_mm": r"(?<!滚子)内径|inner diameter|bore(?: diameter)?",
    "outer_diameter_mm": r"(?<!滚子)外径|outer diameter",
    "bearing_width_mm": r"(?:轴承)?宽(?:度)?|bearing width",
    "roller_diameter_mm": r"滚子直径|roller diameter",
    "roller_length_mm": r"滚子长(?:度)?|(?<=、)长(?:度)?|roller length",
    "pitch_radius_mm": r"节圆半径|pitch radius",
    "inner_race_outer_radius_mm": r"内滚道(?:外)?半径|inner race(?:way)? (?:outer )?radius",
    "outer_race_inner_radius_mm": r"外滚道(?:内)?半径|outer race(?:way)? (?:inner )?radius",
    "cage_inner_radius_mm": r"保持架内半径|cage inner radius",
    "cage_outer_radius_mm": r"保持架外半径|cage outer radius",
    "cage_pocket_clearance_mm": r"兜孔(?:径向)?间隙|(?:cage )?pocket (?:radial )?clearance",
    "cage_to_ring_axial_clearance_mm": (
        r"保持架与套圈(?:每端)?轴向间隙|cage.to.ring axial clearance"
    ),
    "cage_pocket_axial_clearance_mm": (
        r"兜孔与滚子(?:每端)?轴向间隙|(?:cage )?pocket axial clearance"
    ),
    "radial_clearance_mm": r"(?<!兜孔)径向(?:总)?游隙|(?:total )?radial clearance",
    "mesh_bulk_size_mm": r"主体网格(?:尺寸)?|bulk mesh (?:size)?",
    "mesh_contact_size_mm": r"接触(?:区)?网格(?:尺寸)?|接触区|contact mesh (?:size)?",
}
_CAPABILITY_GAPS = {
    "rotation": (
        r"转速|旋转速度|每分钟\s*\d+\s*转|rotational speed",
        "bearing.rotation",
    ),
    "fatigue_life": (r"疲劳寿命|额定寿命|fatigue life", "bearing.fatigue-life"),
    "friction_torque": (r"摩擦(?:力矩|转矩)|friction torque", "bearing.friction-torque"),
    "thermal_coupling": (
        r"热[–-]?固耦合|热[–-]?结构耦合|热力耦合|thermo[ -]?(?:mechanical|elastic) coupling",
        "bearing.thermomechanical",
    ),
    "thermal_field": (
        r"温度场|温升|热源|摩擦生热|热流|导热|传热|热分析|热边界|"
        r"temperature (?:field|rise)|heat (?:source|flux|transfer)|"
        r"thermal (?:analysis|field)|conduction",
        "bearing.thermal",
    ),
    "interference": (r"过盈(?:量|配合)?|interference(?: fit)?|press fit", "bearing.interference"),
    "load_kind": (
        r"轴向\s*(?:载荷|力|负载)|(?:联合|组合|复合)(?:载荷|受载)|"
        r"轴向\s*(?:[+−-]?[0-9]|与径向|和径向)|(?:径向与轴向|径向和轴向)|"
        r"axial (?:load(?:ing)?|force)|combined (?:load|loading)",
        "bearing.axial-load",
    ),
    "row_count": (r"双列|多列|double[ -]row|multi[ -]row", "bearing.alternative-topology"),
    "family": (
        r"(?:深沟)?球轴承|圆锥滚子轴承|球面滚子轴承|调心滚子轴承|滚针轴承|"
        r"ball bearing|(?:tapered|spherical|needle) roller bearing|needle bearing",
        "bearing.alternative-topology",
    ),
}

_NUM = r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+)?"
_SEP = r"""["']?\s*(?:[:：=]|为|是|改成|改为|调整至|to)?\s*["']?"""
_LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "μm": 0.001, "µm": 0.001, "um": 0.001}
_FORCE = {"n": 1.0, "kn": 1000.0, "mn": 0.001}
_ANGLE = {"°": 1.0, "度": 1.0, "deg": 1.0, "degrees": 1.0}
_REFERENCE = r"仅参考|只参考|参考|借鉴|对照|\b(?:reference|refer to|consult)\b"
_NEGATION = (
    r"(?:不需要|不要求|无须|无需)(?:求解|计算|施加|考虑|进行|启用|输出|交付|做|用)?"
    r"|不(?:求解|计算|施加|考虑|进行|启用|输出|交付|做|用)"
    r"|\b(?:no|without|do not (?:solve|apply|model))\b"
)
_REQUEST_ACTION = (
    r"求解|施加|计算|引入|启用|进行|要求|需要|并|交付|输出|改为|改成|改用|采用|建立|\b(?:solve|apply|model|and|with)\b"
)
_INTENT = re.compile(rf"(?:{_REFERENCE})|(?:{_NEGATION})|(?:{_REQUEST_ACTION})", re.I)
_CLAUSE = r"[^，。；,;!?\n]+"


def _span(index: int, match: re.Match, field: str, capability: str, **kwargs) -> RequirementRecord:
    return RequirementRecord(
        original=match[0],
        utterance_index=index,
        start=match.start(),
        end=match.end(),
        target_field=field,
        capability=capability,
        **kwargs,
    )


def _reference(text: str, start: int, end: int) -> bool:
    markers = list(_INTENT.finditer(text, start, end))
    return bool(markers and re.fullmatch(rf"{_REFERENCE}|{_NEGATION}", markers[-1][0], re.I))


# Only the fixed, already supported delivery contract. Unknown words and numerical
# conditions must remain visible when reconciling model-reported spans.
_OUTPUTS = re.compile(
    r"(?:COMSOL\s*)?原生应力图|(?:含解|已解)\s*MPH|目标载荷步(?:的)?(?:应力|位移)|"
    r"应力图|应力|位移|solved MPH|native (?:stress )?plot|target stress|displacement", re.I
)
_REFERENCE_METHOD = re.compile(
    rf"(?:{_REFERENCE})(?:滚子(?:局部)?接触|赫兹接触|Hertz\s*接触)(?:校核|验证)(?:方法)?",
    re.I,
)


def _physics(index: int, text: str) -> Iterator[RequirementRecord]:
    for clause in re.finditer(_CLAUSE, text):
        for field, (pattern, capability) in _CAPABILITY_GAPS.items():
            # Match the entire dimensional phrase, including units with a slash.
            quantity = rf"(?:{_SEP}(?P<number>{_NUM})\s*(?P<unit>r\s*/\s*min|[A-Za-zμµ°]+)?)?"
            if field == "rotation":
                pattern = rf"(?:{pattern})|(?={_NUM}\s*(?:rpm|r\s*/\s*min)(?![A-Za-z]))"
            if field == "load_kind":
                prefix = rf"(?P<force>{_NUM})\s*(?P<force_unit>kN|mN|N)\s*(?:的)?\s*"
                pattern = rf"(?:{prefix})?(?:{pattern})"
            constraint = re.compile(rf"(?:{pattern}){quantity}", re.I)
            for match in constraint.finditer(text, clause.start(), clause.end()):
                reference = _reference(text, clause.start(), match.start())
                yield _span(
                    index,
                    match,
                    field,
                    capability,
                    value=match.groupdict().get("force") or match["number"],
                    unit=match.groupdict().get("force_unit") or match["unit"],
                    status=CoverageStatus.REFERENCE if reference else CoverageStatus.UNSUPPORTED,
                    reason=("仅保留参考或排除意图" if reference else f"缺少物理能力 {capability}"),
                )
        for match in re.compile(
            r"strict_verified|严格(?:物理)?(?:验证|验收|审计|校核|模式)|"
            r"strict (?:physics |physical )?"
            r"(?:verification|validation|audit)|engineering_preview|工程预览|engineering preview",
            re.I,
        ).finditer(text, clause.start(), clause.end()):
            mode = PREVIEW if re.search(r"preview|预览", match[0], re.I) else STRICT
            reference = _reference(text, clause.start(), match.start())
            yield _span(
                index,
                match,
                "acceptance_mode",
                AUDITORS[mode],
                value=mode,
                status=CoverageStatus.REFERENCE if reference else CoverageStatus.COVERED,
                reason="参考或排除的验收等级" if reference else "用户指定验收等级",
            )
        for match in _REFERENCE_METHOD.finditer(text, clause.start(), clause.end()):
            yield _span(
                index, match, "reference_method", BUILD,
                status=CoverageStatus.REFERENCE, reason="仅供接触校核参考",
            )
        for match in _OUTPUTS.finditer(text, clause.start(), clause.end()):
            reference = _reference(text, clause.start(), match.start())
            yield _span(
                index, match, "deliverable", AUDITORS[PREVIEW],
                status=CoverageStatus.REFERENCE if reference else CoverageStatus.COVERED,
                value=match[0], reason="目标解的既有交付项",
            )
        for match in re.compile(r"单列|single[ -]row", re.I).finditer(
            text, clause.start(), clause.end()
        ):
            yield _span(index, match, "row_count", BUILD, value=1, reason="单列拓扑")
        for match in re.compile(
            r"圆柱滚子轴承|cylindrical roller bearing|cylindrical_roller|三维|3D|二维|2D", re.I
        ).finditer(text, clause.start(), clause.end()):
            token = match[0].lower()
            field = "model_dimension" if token in {"三维", "3d", "二维", "2d"} else "family"
            if field == "model_dimension":
                value = 2 if token in {"二维", "2d"} else 3
            else:
                value = "cylindrical_roller"
            yield _span(index, match, field, BUILD, value=value, reason="已注册规格拓扑")


def _number_record(index, match, field, factors, canonical, *, capability=BUILD):
    raw = match["unit"] or ""
    factor = factors.get(raw.lower()) if raw else (1.0 if canonical is None else None)
    normalized_unit = {
        "mm": "mm", "N": "N", "deg": "deg",
    }.get(canonical)
    if normalized_unit is None:
        if field.endswith("_mm"):
            normalized_unit = "mm"
        elif field.endswith("_deg"):
            normalized_unit = "deg"
    if factors is _FORCE and raw == "MN":
        factor = None
    value = float(match["number"].replace("−", "-"))
    valid = factor is not None and math.isfinite(value * factor)
    return _span(
        index,
        match,
        field,
        capability,
        unit=raw or normalized_unit,
        canonical_unit=normalized_unit,
        value=value * factor if valid else None,
        status=CoverageStatus.COVERED if valid else CoverageStatus.CLARIFICATION,
        reason=f"已解析数值（{normalized_unit or '无量纲'}）" if valid else "请确认数值和单位",
    )


def _numeric(
    index: int, text: str, physical: list[RequirementRecord]
) -> Iterator[RequirementRecord]:
    shared_mm = bool(
        re.search(r"(?:长度单位均为|长度单位为)\s*mm|(?:all )?lengths in mm", text, re.I)
    )
    for field, alias in _LENGTH_FIELDS.items():
        pattern = (
            rf"(?P<label>\b{field}\b|{alias}){_SEP}(?P<number>{_NUM})"
            r"\s*(?P<unit>[A-Za-zμµ]+)?"
        )
        for match in re.finditer(pattern, text, re.I):
            unit_optional = match["label"].lower() == field or shared_mm
            yield _number_record(index, match, field, _LENGTH, None if unit_optional else "mm")
    # The manual's complete request writes the two cage radii as one pair.
    pair = (
        rf"保持架内外半径{_SEP}(?P<inner>{_NUM})\s*(?:和|与|、|/)\s*"
        rf"(?P<outer>{_NUM})\s*(?P<unit>[A-Za-zμµ]+)?"
    )
    for match in re.finditer(pair, text, re.I):
        unit = match["unit"] or ("mm" if shared_mm else "")
        factor = _LENGTH.get(unit.lower())
        for side in ("inner", "outer"):
            value = float(match[side].replace("−", "-"))
            valid = factor is not None and math.isfinite(value * factor)
            yield _span(
                index,
                match,
                f"cage_{side}_radius_mm",
                BUILD,
                unit=unit or None,
                canonical_unit="mm",
                value=value * factor if valid else None,
                status=CoverageStatus.COVERED if valid else CoverageStatus.CLARIFICATION,
                reason="用户指定保持架半径" if valid else "请确认保持架半径的数值和单位",
            )
    count_pattern = (
        rf"roller_count{_SEP}(?P<named>{_NUM})|"
        rf"(?P<count>{_NUM})\s*(?:个\s*)?(?:滚子|rollers(?![A-Za-z]))"
    )
    for match in re.finditer(count_pattern, text, re.I):
        value = float((match["named"] or match["count"]).replace("−", "-"))
        yield _span(index, match, "roller_count", BUILD, value=value, reason="用户指定滚子数")
    for field, pattern, units in (
        (
            "roller_phase_deg",
            rf"(?:roller_phase_deg|(?:初始)?相位|roller phase){_SEP}"
            rf"(?P<number>{_NUM})\s*(?P<unit>[A-Za-z°]+|度)?",
            _ANGLE,
        ),
        (
            "solver_relative_tolerance",
            rf"(?:solver_relative_tolerance|(?:求解器?)?相对容差|solver relative tolerance){_SEP}"
            rf"(?P<number>{_NUM})(?P<unit>%)?",
            {},
        ),
    ):
        for match in re.finditer(pattern, text, re.I):
            yield _number_record(index, match, field, units, None)
    for match in re.finditer(
        rf"(?:直径游隙|diametral clearance|径向(?:单侧|每侧)游隙|单侧(?:径向)?(?:游隙|间隙))"
        rf"(?:{_SEP}(?P<number>{_NUM})\s*(?P<unit>[A-Za-zμµ]+)?)?",
        text,
        re.I,
    ):
        yield _span(
            index,
            match,
            "radial_clearance_mm",
            "bearing.positive-radial-clearance",
            value=match["number"],
            unit=match["unit"],
            status=CoverageStatus.CLARIFICATION,
            reason="请确认测量定义并给出总径向游隙",
        )
    for match in re.finditer(
        rf"(?:load_direction{_SEP})?(?P<direction>[+−-][XYZ])(?![A-Za-z0-9_])", text, re.I
    ):
        direction = match["direction"].upper().replace("−", "-")
        yield _span(
            index, match, "load_direction", PARAMETER, value=direction, reason="用户指定载荷方向"
        )
    force_pattern = (
        rf"(?:target_radial_load_n{_SEP}(?P<json>{_NUM})|"
        rf"(?P<number>{_NUM})\s*(?P<unit>kN|mN|N)(?![A-Za-z0-9_/]))"
    )
    # Only skip a force when the capability check has actually claimed its span.
    forces = [
        match for match in re.finditer(force_pattern, text, re.I)
        if not any(
            r.target_field == "load_kind" and r.start <= match.start() and r.end >= match.end()
            for r in physical
        )
    ]
    for i, match in enumerate(forces):
        if i + 1 < len(forces) and re.fullmatch(
            r"\s*(?:改成|改为|调整至|变为|to|->|→)\s*",
            text[match.end() : forces[i + 1].start()],
            re.I,
        ):
            number = match["json"] or match["number"]
            if match["unit"] == "MN":
                yield _number_record(
                    index, match, "prior_target_radial_load_n", _FORCE, "N", capability=PARAMETER
                )
                continue
            yield _span(
                index,
                match,
                "prior_target_radial_load_n",
                PARAMETER,
                unit=match["unit"] or "N",
                canonical_unit="N",
                value=float(number.replace("−", "-"))
                * _FORCE.get((match["unit"] or "N").lower(), 1),
                reason="载荷变更的旧值",
            )
        elif match["json"] is not None:
            yield _span(
                index,
                match,
                "target_radial_load_n",
                PARAMETER,
                unit="N",
                canonical_unit="N",
                value=float(match["json"].replace("−", "-")),
                reason="用户指定载荷",
            )
        else:
            yield _number_record(
                index, match, "target_radial_load_n", _FORCE, "N", capability=PARAMETER
            )


_CONNECTORS = re.compile(
    r"[\s，。；、,;.!?？：:]+|建立|一个|仅参考|只参考|参考|借鉴|对照|仍|的|出图方式|"
    r"校核方法|校核|验收|交付|目标载荷步|只做|和|与|按|并|另外|另加|同时|"
    rf"(?:{_NEGATION})|求解|施加|输出",
    re.I,
)


def _unresolved_quote(text: str, start: int, end: int, local: list[RequirementRecord]) -> bool:
    # Blank only positions already accounted for by a local check. A mixed quote
    # still requires clarification for any residue, even after a known prefix.
    residual = list(text[start:end])
    covered = False
    for item in local:
        if item.target_field == "unmapped" or item.start is None or item.end is None:
            continue
        left = max(item.start, start) - start
        right = min(item.end, end) - start
        if left < right:
            residual[left:right] = " " * (right - left)
            covered = True
    return not covered or bool(_CONNECTORS.sub("", "".join(residual)))


def check_requirements(
    utterances: list[str],
    proposal: dict,
    current: BearingSpec | None,
    acceptance_mode: str | None,
    unmapped: list[str],
) -> RequirementCoverage:
    records: list[RequirementRecord] = []
    for index, text in enumerate(utterances):
        physical = list(_physics(index, text))
        local = [*physical, *_numeric(index, text, physical)]
        for match in re.finditer(
            rf"{_NUM}\s*(?:N\s*/\s*mm|mm|cm|μm|µm|um|m|MPa|GPa|Pa|psi|W|kW|K|°C|"
            r"rpm|lbf|kgf)(?![A-Za-z0-9_])",
            text,
            re.I,
        ):
            if not any(r.start <= match.start() < r.end for r in local):
                local.append(
                    _span(
                        index,
                        match,
                        "unmapped",
                        BUILD,
                        status=CoverageStatus.CLARIFICATION,
                        reason="该物理量没有可定位的规格字段",
                    )
                )
        for quote in unmapped:
            if quote and (start := text.find(quote)) >= 0:
                if not _unresolved_quote(text, start, start + len(quote), local):
                    continue
                local.append(
                    RequirementRecord(
                        original=quote,
                        utterance_index=index,
                        start=start,
                        end=start + len(quote),
                        target_field="unmapped",
                        capability=BUILD,
                        status=CoverageStatus.CLARIFICATION,
                        reason="模型报告未映射条件，需确认规格字段或能力",
                    )
                )
        records.extend(local)
    for record in records:
        if record.status != CoverageStatus.COVERED:
            continue
        field = record.target_field
        expected = proposal.get(field)
        if field == "deliverable":
            continue
        if field == "row_count":
            expected = 1
        elif field in {"family", "model_dimension"}:
            expected = "cylindrical_roller" if field == "family" else 3
        elif field == "acceptance_mode":
            expected = acceptance_mode
        elif field == "prior_target_radial_load_n":
            expected = current.target_radial_load_n if current else None
        if isinstance(expected, (float, int)) and isinstance(record.value, (float, int)):
            matches = math.isclose(expected, record.value, rel_tol=1e-10, abs_tol=1e-10)
        else:
            matches = record.value is not None and expected == record.value
        if not matches:
            unsupported_direction = field == "load_direction" and record.value in {"+Z", "-Z"}
            record.status = (
                CoverageStatus.UNSUPPORTED
                if unsupported_direction
                else CoverageStatus.CLARIFICATION
            )
            record.reason = f"{field} 明示值 {record.value} 与当前提案或执行选项 {expected} 不一致"
        elif record.value is not None:
            record.reason += f"；已核对 {field}"
    anchored = {r.target_field for r in records}
    for field, value in proposal.items():
        if field not in anchored:
            records.append(
                RequirementRecord(
                    target_field=field,
                    capability=BUILD,
                    value=value,
                    status=CoverageStatus.CLARIFICATION,
                    reason="提案值缺少可核对的原文和单位",
                )
            )
    if any(quote and not any(quote in text for text in utterances) for quote in unmapped):
        records.append(
            RequirementRecord(
                target_field="unmapped",
                capability=BUILD,
                status=CoverageStatus.CLARIFICATION,
                reason="模型报告的未映射条件无法在原文定位",
            )
        )
    return RequirementCoverage(records=records)
