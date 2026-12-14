"""Natural-language contract for strict cylindrical-roller Web runs."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Any


class StrictBearingRequestError(ValueError):
    """A user-correctable strict-bearing request error."""

    def __init__(self, message: str, *, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or [message]


@dataclass(frozen=True)
class StrictBearingParameters:
    """All physical parameters accepted by the strict cylindrical runner."""

    target_load_n: float = 10.099982438539563
    load_axis: str = "x"
    load_sign: int = 1
    cage_pocket_clearance_mm: float = 0.2
    roller_angular_offset_deg: float = 0.0
    roller_count: int = 12
    inner_diameter_mm: float = 40.0
    outer_diameter_mm: float = 80.0
    bearing_width_mm: float = 18.0
    roller_diameter_mm: float = 8.0
    roller_length_mm: float = 16.0
    pitch_radius_mm: float = 31.0
    inner_race_outer_radius_mm: float = 27.0
    outer_race_inner_radius_mm: float = 35.0
    cage_inner_radius_mm: float = 27.2
    cage_outer_radius_mm: float = 34.8

    def public(self) -> dict[str, Any]:
        return asdict(self)

    def cli_args(self) -> list[str]:
        values = self.public()
        result: list[str] = []
        for name, value in values.items():
            flag = "--strict-" + name.replace("_", "-")
            result.extend([flag, str(value)])
        return result


_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "target_load_n": ("目标径向载荷", "径向载荷", "目标合力", "目标载荷", "radial load", "load"),
    "cage_pocket_clearance_mm": (
        "保持架兜孔间隙",
        "兜孔间隙",
        "保持架间隙",
        "cage pocket clearance",
    ),
    "roller_angular_offset_deg": (
        "滚子及兜孔周向相位偏置",
        "滚子周向相位偏置",
        "周向相位偏置",
        "滚子相位",
        "周向相位",
        "angular offset",
        "phase offset",
    ),
    "roller_count": ("滚子数量", "滚子个数", "roller count", "rollers"),
    "inner_diameter_mm": ("轴承内径", "内圈内径", "内径", "inner diameter", "bore diameter", "id"),
    "outer_diameter_mm": ("轴承外径", "外圈外径", "外径", "outer diameter", "od"),
    "bearing_width_mm": ("轴承宽度", "总宽度", "bearing width", "width"),
    "roller_diameter_mm": ("滚子直径", "roller diameter"),
    "roller_length_mm": ("滚子长度", "roller length"),
    "pitch_radius_mm": ("滚子节圆半径", "节圆半径", "pitch radius"),
    "inner_race_outer_radius_mm": (
        "内滚道外半径",
        "内圈滚道半径",
        "inner race outer radius",
        "inner raceway radius",
    ),
    "outer_race_inner_radius_mm": (
        "外滚道内半径",
        "外圈滚道半径",
        "outer race inner radius",
        "outer raceway radius",
    ),
    "cage_inner_radius_mm": ("保持架内半径", "cage inner radius"),
    "cage_outer_radius_mm": ("保持架外半径", "cage outer radius"),
}

_PITCH_DIAMETER_ALIASES = ("滚子节圆直径", "节圆直径", "pitch diameter")
_NUMBER = r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
_SEPARATOR = r"\s*(?:修改为|调整为|改为|设置为|设为|取|是|为|=|:|：)?\s*"


def _unit_factor(unit: str, *, kind: str) -> float:
    normalized = unit.strip().lower().replace("μ", "u").replace("µ", "u")
    if kind == "length":
        factors = {
            "": 1.0,
            "mm": 1.0,
            "毫米": 1.0,
            "cm": 10.0,
            "m": 1000.0,
            "um": 0.001,
            "微米": 0.001,
        }
    elif kind == "force":
        factors = {"": 1.0, "n": 1.0, "牛": 1.0, "牛顿": 1.0, "kn": 1000.0}
    else:
        factors = {"": 1.0, "°": 1.0, "deg": 1.0, "度": 1.0}
    if normalized not in factors:
        raise StrictBearingRequestError(f"不支持的单位 {unit!r}")
    return factors[normalized]


def _extract_named_number(text: str, aliases: tuple[str, ...], *, kind: str) -> float | None:
    alias_pattern = "|".join(re.escape(item) for item in sorted(aliases, key=len, reverse=True))
    units = {
        "length": r"(mm|毫米|cm|m|um|μm|µm|微米)?",
        "force": r"(kN|N|牛顿|牛)?",
        "angle": r"(°|deg|度)?",
        "count": r"(个)?",
    }[kind]
    match = re.search(
        rf"(?:{alias_pattern}){_SEPARATOR}{_NUMBER}\s*{units}",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2) or ""
    if kind == "count":
        return value
    return value * _unit_factor(unit, kind=kind)


def parse_strict_bearing_changes(text: str) -> dict[str, Any]:
    """Extract explicitly supplied strict-run parameters from Chinese or English text."""
    changes: dict[str, Any] = {}
    kinds = {
        "target_load_n": "force",
        "roller_angular_offset_deg": "angle",
        "roller_count": "count",
    }
    for field_name, aliases in _FIELD_ALIASES.items():
        value = _extract_named_number(text, aliases, kind=kinds.get(field_name, "length"))
        if value is not None:
            changes[field_name] = (
                int(value) if field_name == "roller_count" and value.is_integer() else value
            )

    count_match = re.search(r"(\d+)\s*(?:个)?\s*滚子", text, flags=re.IGNORECASE)
    if count_match:
        changes["roller_count"] = int(count_match.group(1))

    pitch_diameter = _extract_named_number(text, _PITCH_DIAMETER_ALIASES, kind="length")
    if pitch_diameter is not None:
        changes["pitch_radius_mm"] = pitch_diameter / 2.0

    direction_patterns = (
        (r"(?:沿|方向|载荷(?:方向)?(?:为|是|:|：)?\s*)?\+\s*[xX](?:\s*方向)?", "x", 1),
        (r"(?:沿|方向|载荷(?:方向)?(?:为|是|:|：)?\s*)?-\s*[xX](?:\s*方向)?", "x", -1),
        (r"(?:沿|方向|载荷(?:方向)?(?:为|是|:|：)?\s*)?\+\s*[yY](?:\s*方向)?", "y", 1),
        (r"(?:沿|方向|载荷(?:方向)?(?:为|是|:|：)?\s*)?-\s*[yY](?:\s*方向)?", "y", -1),
        (r"[xX]\s*(?:轴)?正向", "x", 1),
        (r"[xX]\s*(?:轴)?负向", "x", -1),
        (r"[yY]\s*(?:轴)?正向", "y", 1),
        (r"[yY]\s*(?:轴)?负向", "y", -1),
    )
    for pattern, axis, sign in direction_patterns:
        if re.search(pattern, text):
            changes["load_axis"] = axis
            changes["load_sign"] = sign
            break
    return changes


def resolve_strict_bearing_parameters(
    text: str,
    *,
    previous: StrictBearingParameters | None = None,
) -> tuple[StrictBearingParameters, dict[str, Any], list[str]]:
    """Merge a turn, derive coupled geometry, and reject impossible configurations."""
    base = previous or StrictBearingParameters()
    explicit = parse_strict_bearing_changes(text)
    if not explicit:
        raise StrictBearingRequestError(
            "没有识别到可执行的圆柱滚子轴承参数。请使用“参数名: 数值[单位]”描述至少一个参数。"
        )
    values = base.public()
    values.update(explicit)
    derived: list[str] = []

    radial_driver_changed = bool({"pitch_radius_mm", "roller_diameter_mm"} & explicit.keys())
    if radial_driver_changed:
        pitch = float(values["pitch_radius_mm"])
        roller_radius = float(values["roller_diameter_mm"]) / 2.0
        if "inner_race_outer_radius_mm" not in explicit:
            values["inner_race_outer_radius_mm"] = pitch - roller_radius
            derived.append("内滚道外半径按节圆半径−滚子半径联动")
        if "outer_race_inner_radius_mm" not in explicit:
            values["outer_race_inner_radius_mm"] = pitch + roller_radius
            derived.append("外滚道内半径按节圆半径+滚子半径联动")
        if "cage_inner_radius_mm" not in explicit:
            values["cage_inner_radius_mm"] = float(values["inner_race_outer_radius_mm"]) + 0.2
            derived.append("保持架内半径保持 0.2 mm 径向间隔")
        if "cage_outer_radius_mm" not in explicit:
            values["cage_outer_radius_mm"] = float(values["outer_race_inner_radius_mm"]) - 0.2
            derived.append("保持架外半径保持 0.2 mm 径向间隔")

    if "roller_length_mm" in explicit and "bearing_width_mm" not in explicit:
        roller_length = float(values["roller_length_mm"])
        if roller_length > float(values["bearing_width_mm"]):
            values["bearing_width_mm"] = roller_length + 2.0
            derived.append("轴承宽度自动扩展为滚子长度+2 mm")

    params = StrictBearingParameters(**values)
    validate_strict_bearing_parameters(params)
    return params, explicit, derived


def validate_strict_bearing_parameters(params: StrictBearingParameters) -> None:
    errors: list[str] = []
    positive_fields = {
        "目标载荷": params.target_load_n,
        "内径": params.inner_diameter_mm,
        "外径": params.outer_diameter_mm,
        "轴承宽度": params.bearing_width_mm,
        "滚子直径": params.roller_diameter_mm,
        "滚子长度": params.roller_length_mm,
        "节圆半径": params.pitch_radius_mm,
    }
    errors.extend(f"{name}必须大于 0" for name, value in positive_fields.items() if value <= 0)
    if params.roller_count < 3:
        errors.append("滚子数量不能小于 3")
    if params.cage_pocket_clearance_mm < 0:
        errors.append("兜孔间隙不能为负数")
    if params.inner_diameter_mm >= params.outer_diameter_mm:
        errors.append("内径必须小于外径")
    if params.bearing_width_mm < params.roller_length_mm:
        errors.append("轴承宽度必须不小于滚子长度")
    if params.inner_diameter_mm / 2 >= params.inner_race_outer_radius_mm:
        errors.append("内径半径必须小于内滚道外半径，内圈需要正厚度")
    if params.outer_race_inner_radius_mm >= params.outer_diameter_mm / 2:
        errors.append("外滚道内半径必须小于外径半径，外圈需要正厚度")
    if not params.inner_race_outer_radius_mm < params.outer_race_inner_radius_mm:
        errors.append("内滚道外半径必须小于外滚道内半径")

    expected_inner = params.pitch_radius_mm - params.roller_diameter_mm / 2
    expected_outer = params.pitch_radius_mm + params.roller_diameter_mm / 2
    tolerance = 1.0e-6
    if not math.isclose(params.inner_race_outer_radius_mm, expected_inner, abs_tol=tolerance):
        errors.append(f"接触几何不闭合：内滚道外半径应为 {expected_inner:.6g} mm")
    if not math.isclose(params.outer_race_inner_radius_mm, expected_outer, abs_tol=tolerance):
        errors.append(f"接触几何不闭合：外滚道内半径应为 {expected_outer:.6g} mm")
    if not (
        params.inner_race_outer_radius_mm
        < params.cage_inner_radius_mm
        < params.cage_outer_radius_mm
        < params.outer_race_inner_radius_mm
    ):
        errors.append("保持架内/外半径必须依次位于内滚道与外滚道之间")

    center_spacing = 2 * params.pitch_radius_mm * math.sin(math.pi / params.roller_count)
    pocket_diameter = params.roller_diameter_mm + 2 * params.cage_pocket_clearance_mm
    if center_spacing <= pocket_diameter:
        errors.append(
            f"滚子或兜孔周向重叠：中心距 {center_spacing:.4g} mm "
            f"不大于兜孔直径 {pocket_diameter:.4g} mm"
        )
    if params.load_axis not in {"x", "y"} or params.load_sign not in {-1, 1}:
        errors.append("径向载荷方向只支持 ±X 或 ±Y")
    if errors:
        raise StrictBearingRequestError("参数未通过几何/物理预检", errors=errors)


def looks_like_strict_cylindrical_request(text: str, *, continuing: bool = False) -> bool:
    lowered = text.lower()
    topology = any(token in lowered for token in ("圆柱滚子", "cylindrical roller"))
    bearing = "轴承" in lowered or "bearing" in lowered
    return continuing or topology or (bearing and bool(parse_strict_bearing_changes(text)))
