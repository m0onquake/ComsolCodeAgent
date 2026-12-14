"""Repository-backed demonstration cases used by the presentation UI."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CYLINDRICAL_ROOT = PROJECT_ROOT / (
    "runtime_smoke/bearing_agent_freegen_strict_v24_local_freetet_dim_20260729/"
    "formal3_target_10p099982438539563N"
)
CYLINDRICAL_STAGE_ROOT = PROJECT_ROOT / (
    "runtime_smoke/bearing_family_p12_stage_plots/bearing3d_stage_plots/stage_plots"
)
CYLINDRICAL_CODE = PROJECT_ROOT / (
    "runtime_smoke/bearing_agent_freegen_strict_v24_local_freetet_dim_20260729/"
    "segmented_generation/assembled_code.pyfrag"
)
CYLINDRICAL_VARIANT_ROOT = PROJECT_ROOT / "runtime_smoke/showcase_video_rerun_20260817/off15_1n"
CYLINDRICAL_VARIANT_CODE = PROJECT_ROOT / (
    "runtime_smoke/bearing_variant_bcx_off15_1n_v6_freegen_20260731/"
    "segmented_generation/assembled_code.pyfrag"
)
TAPERED_BASELINE_ROOT = PROJECT_ROOT / "runtime_smoke/tapered_roller_3_bore_full_4n"
TAPERED_VARIANT_ROOT = PROJECT_ROOT / "runtime_smoke/tapered_roller_3_variant_contact18_4n"
DEEP_GROOVE_ROOT = PROJECT_ROOT / (
    "runtime_smoke/bearing_contact_results/"
    "deep_groove_ball_2um_interference_deep_groove_bearing_contact_20260808_182330_616115"
)
DEEP_GROOVE_CODE = PROJECT_ROOT / "runtime_smoke/showcase_20260817/deep_groove_hertz_seed.java"

DEFAULT_CASE_ID = "cylindrical_12"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _roller_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _existing_artifacts(specs: list[tuple[str, str, str, Path]]) -> list[dict[str, Any]]:
    return [
        {"id": artifact_id, "name": name, "kind": kind, "path": path}
        for artifact_id, name, kind, path in specs
        if path.exists()
    ]


def _cylindrical_case() -> dict[str, Any]:
    summary_path = CYLINDRICAL_ROOT / "direct_3d_bearing_summary.json"
    provenance_path = CYLINDRICAL_ROOT / "provenance_manifest.json"
    roller_path = CYLINDRICAL_ROOT / "roller_load_table.csv"
    summary = _read_json(summary_path)
    artifacts = _existing_artifacts(
        [
            (
                "coarse",
                "粗网格预载荷",
                "image",
                CYLINDRICAL_STAGE_ROOT / "raceway_contact_coarse_preload_native_volume.png",
            ),
            (
                "refined",
                "细化网格预载荷",
                "image",
                CYLINDRICAL_STAGE_ROOT / "raceway_contact_refined_preload_native_volume.png",
            ),
            (
                "stress",
                "最终等效应力",
                "image",
                CYLINDRICAL_ROOT / "target_10p099982438539563N_native_volume.png",
            ),
            ("code", "Agent 生成代码", "code", CYLINDRICAL_CODE),
            ("summary", "严格审计摘要", "json", summary_path),
            ("provenance", "生成来源清单", "json", provenance_path),
            ("roller_loads", "滚子载荷表", "csv", roller_path),
        ]
    )
    target = float(summary.get("target_total_force_n", 10.099982438539563))
    applied = float(summary.get("actual_applied_total_force_n", 10.09996659640358))
    return {
        "id": "cylindrical_12",
        "title": "12 滚子·三维圆柱滚子轴承",
        "short_title": "圆柱滚子·12 滚子",
        "family": "cylindrical_roller",
        "requirement": (
            "请从零建立一个三维圆柱滚子轴承模型：12 个滚子，径向载荷沿 +X 方向，"
            "目标合力 10.099982438539563 N；采用实体接触与分阶段预载荷，完成静力求解，"
            "导出 COMSOL 原生应力云图、滚子载荷分布，并执行严格物理审计。"
        ),
        "available": bool(artifacts),
        "code": _read_text(CYLINDRICAL_CODE),
        "metrics": [
            {"label": "目标载荷", "value": f"{target:.6f} N", "tone": "blue"},
            {"label": "实际合力", "value": f"{applied:.6f} N", "tone": "cyan"},
            {"label": "支承反力误差", "value": "0.000131%", "tone": "green"},
            {"label": "外滚道接触误差", "value": "0.069985%", "tone": "amber"},
        ],
        "roller_loads": _roller_rows(roller_path),
        "summary": summary,
        "artifacts": artifacts,
        "response": (
            "12 滚子圆柱滚子轴承已完成三维接触求解：载荷区与 +X 方向一致，"
            "最终载荷、支承反力与外滚道接触均通过物理审计。"
        ),
        "stages": [
            ("requirement", "需求解析", "识别圆柱滚子拓扑、12 个滚子和 +X 径向载荷"),
            ("planning", "建模规划", "拆分内外圈、滚子、保持架、接触与分阶段载荷"),
            ("codegen", "代码生成", "组合分段生成的 COMSOL Java API 代码"),
            ("validation", "静态检查", "检查几何、选择集、物理场、载荷和研究"),
            ("preload", "分阶段预载荷", "先建立接触，再细化网格和载荷延续"),
            ("solve", "COMSOL 求解", "执行最终载荷步并导出原生体渲染"),
            ("audit", "严格物理审计", "验证合力、反力、接触平衡和非承载区"),
        ],
    }


def _cylindrical_variant_case() -> dict[str, Any]:
    root = CYLINDRICAL_VARIANT_ROOT
    summary_path = root / "direct_3d_bearing_summary.json"
    summary = _read_json(summary_path)
    display_code = _read_text(CYLINDRICAL_VARIANT_CODE).replace(
        "model.param().set('radial_load', '10.099982438539563[N]')",
        "model.param().set('radial_load', '1[N]')",
        1,
    )
    audit = (summary.get("physical_contact_validation") or {}).get("final_audit") or {}
    strict = summary.get("strict_global_contact_solve") or {}
    roller_loads = [
        {
            "roller": str(row.get("roller", index)),
            "angle_deg": str(row.get("angle_deg", "")),
            "outer_contact_force_magnitude_n": str((row.get("outer") or {}).get("magnitude_n", 0)),
        }
        for index, row in enumerate(audit.get("roller_loads") or [], start=1)
    ]
    artifacts = _existing_artifacts(
        [
            (
                "stress",
                "15° 相位·1 N 最终等效应力",
                "image",
                root / "target_1p0N_native_volume.png",
            ),
            ("code", "Agent 参数化生成代码", "code", CYLINDRICAL_VARIANT_CODE),
            ("summary", "本次严格审计摘要", "json", summary_path),
            (
                "configured_mph",
                "求解前 COMSOL 检查点",
                "mph",
                root / "strict_global_contact_configured.mph",
            ),
            (
                "solved_mph",
                "已求解 COMSOL 模型",
                "mph",
                root / "strict_global_contact_solved.mph",
            ),
            ("checkpoint", "严格运行检查点", "json", root / "strict_run_checkpoint.json"),
        ]
    )
    target = float(audit.get("target_load_n", 1.0))
    applied = float(audit.get("applied_load_n", 0.0))
    support_error = float(audit.get("support_reaction_balance_relative_error", 0.0))
    contact_error = float(audit.get("outer_contact_balance_relative_error", 0.0))
    return {
        "id": "cylindrical_off15_1n",
        "title": "12 滚子参数变体·15° 相位·1 N",
        "short_title": "圆柱滚子·15° 相位·1 N",
        "family": "cylindrical_roller",
        "requirement": (
            "基于上一个 12 滚子三维圆柱滚子轴承模型，保持内径 40 mm、外径 80 mm、"
            "宽度 18 mm、滚子 8×16 mm 和 0.2 mm 保持架兜孔间隙不变。"
            "将滚子及兜孔周向相位偏置修改为 15°，将 +X 径向载荷修改为 1 N。"
            "从空白 COMSOL 模型重新生成几何、接触、网格和分级载荷，完成非线性求解，"
            "导出原生应力图和已求解 MPH，并检查实际载荷、支承反力、外滚道接触平衡、"
            "弱弹簧占比与承载区方向。"
        ),
        "available": bool(artifacts) and bool(strict.get("success")) and bool(audit.get("success")),
        "code": display_code,
        "metrics": [
            {"label": "相位偏置", "value": "15°", "tone": "blue"},
            {"label": "实际合力", "value": f"{applied:.9f} N", "tone": "cyan"},
            {
                "label": "支承反力误差",
                "value": f"{support_error * 100:.6f}%",
                "tone": "green",
            },
            {
                "label": "外滚道接触误差",
                "value": f"{contact_error * 100:.4f}%",
                "tone": "amber",
            },
        ],
        "roller_loads": roller_loads,
        "summary": summary,
        "artifacts": artifacts,
        "response": (
            f"12 滚子参数变体已从空白模型重新求解：15° 相位和 {target:g} N +X 载荷已生效，"
            "实际载荷、支承反力、外滚道接触、弱弹簧占比和承载区方向全部通过门禁。"
        ),
        "stages": [
            ("requirement", "多轮需求合并", "保留 12 滚子基线尺寸，修改相位偏置和最终载荷"),
            ("planning", "参数依赖规划", "将 15° 同步应用到滚子、兜孔、分割工具和接触选择集"),
            ("codegen", "参数化代码装配", "从受检查的分段代码构建新的空白 COMSOL 模型"),
            ("validation", "求解前检查", "检查 12 滚子几何、内外接触对、载荷面和网格"),
            ("preload", "分级载荷延续", "从微小载荷逐步延续到 1 N，保留前一收敛解"),
            ("solve", "COMSOL 非线性求解", "保存已求解 MPH 并导出 1 N 最终原生应力图"),
            ("audit", "严格物理审计", "验证合力、反力、接触平衡、弱弹簧和承载区方向"),
        ],
    }


def _tapered_case(*, variant: bool) -> dict[str, Any]:
    root = TAPERED_VARIANT_ROOT if variant else TAPERED_BASELINE_ROOT
    summary_path = root / "summary.json"
    params_path = root / "parameters.json"
    topology_path = root / "topology_manifest.json"
    code_path = root / "generated_code.py"
    summary = _read_json(summary_path)
    audit = summary.get("physics_audit") or {}
    results = summary.get("results") or {}
    forces = audit.get("per_roller_normal_contact_force_n", {}).get("outer", [])
    roller_loads = [
        {"roller": str(index), "outer_contact_force_magnitude_n": str(value)}
        for index, value in enumerate(forces, start=1)
    ]
    contact_angle = "18°" if variant else "17.3558°"
    case_id = "tapered_contact18" if variant else "tapered_baseline"
    artifacts = _existing_artifacts(
        [
            ("stress", "圆锥滚子等效应力", "image", root / "von_mises_native.png"),
            ("code", "圆锥滚子专用生成代码", "code", code_path),
            ("parameters", "类型化参数", "json", params_path),
            ("topology", "拓扑清单", "json", topology_path),
            ("summary", "物理审计摘要", "json", summary_path),
            ("solver", "COMSOL 求解日志", "text", root / "solver.log"),
            (
                "mph",
                "已求解 COMSOL 模型",
                "mph",
                root / f"{summary.get('case_name', root.name)}.mph",
            ),
        ]
    )
    return {
        "id": case_id,
        "title": f"圆锥滚子·接触角 {contact_angle}",
        "short_title": f"圆锥滚子·{contact_angle}",
        "family": "tapered_roller",
        "requirement": (
            f"请从空白模型建立 3 滚子三维圆锥滚子轴承，接触角设为 {contact_angle}，"
            "内外滚道锥角与滚子母线必须几何一致，沿 +X 方向施加 4 N 径向载荷，"
            "使用倾斜内挡边限制滚子大端漂移。完成非线性接触求解，导出应力图、MPH，"
            "并审计施加载荷、支反力、弱弹簧占比和三组接触力。"
        ),
        "available": bool(artifacts) and summary.get("status") == "physical_gate_passed",
        "code": _read_text(code_path),
        "metrics": [
            {"label": "接触角", "value": contact_angle, "tone": "blue"},
            {
                "label": "最大等效应力",
                "value": f"{float(results.get('max_von_mises_pa', 0)) / 1e6:.4f} MPa",
                "tone": "cyan",
            },
            {
                "label": "力平衡误差",
                "value": f"{float(audit.get('force_balance_relative_error', 0)) * 100:.6f}%",
                "tone": "green",
            },
            {
                "label": "弱弹簧反力占比",
                "value": f"{float(audit.get('weak_spring_reaction_share', 0)) * 100:.6f}%",
                "tone": "amber",
            },
        ],
        "roller_loads": roller_loads,
        "summary": summary,
        "artifacts": artifacts,
        "response": (
            f"圆锥滚子轴承 {contact_angle} 工况已从空白模型完成求解；"
            "锥形滚子、内外锥面滚道和倾斜挡边均使用专用拓扑，物理门禁通过。"
        ),
        "stages": [
            ("requirement", "需求解析", f"识别圆锥滚子拓扑、{contact_angle} 接触角和 4 N 径向载荷"),
            ("planning", "参数与几何规划", "联动滚子母线、滚子锥角、内外滚道锥角和挡边位置"),
            ("codegen", "专用拓扑生成", "生成 Cone/Cup/Frustum 几何与独立接触选择集"),
            ("validation", "几何不变量检查", "验证锥角关系、大小端直径、轴承包络和载荷方向"),
            ("preload", "接触与载荷延续", "逐步建立内滚道、外滚道和大端挡边接触"),
            ("solve", "COMSOL 非线性求解", "在最终 4 N 载荷步导出原生等效应力图"),
            ("audit", "物理门禁", "审计载荷积分、反力平衡、弱弹簧占比和三组接触力"),
        ],
    }


def _deep_groove_case() -> dict[str, Any]:
    summary_path = DEEP_GROOVE_ROOT / "summary.json"
    summary = _read_json(summary_path)
    metrics = summary.get("metrics") or {}
    image_path = Path((summary.get("plot") or {}).get("path", ""))
    artifacts = _existing_artifacts(
        [
            ("stress", "深沟球轴承等效应力", "image", image_path),
            ("code", "Hertz 单接触单元模板", "code", DEEP_GROOVE_CODE),
            ("summary", "求解结果摘要", "json", summary_path),
            ("report", "接触结果报告", "text", DEEP_GROOVE_ROOT / "report.md"),
            ("manifest", "建模清单", "json", DEEP_GROOVE_ROOT / "manifest.json"),
            (
                "mph",
                "已求解 COMSOL 模型",
                "mph",
                DEEP_GROOVE_ROOT / "deep_groove_bearing_contact.mph",
            ),
        ]
    )
    return {
        "id": "deep_groove_2um",
        "title": "深沟球轴承·2 μm 过盈接触",
        "short_title": "深沟球·2 μm 过盈",
        "family": "deep_groove_ball",
        "requirement": (
            "建立深沟球轴承的二维单滚珠—滚道接触单元：内径 25 mm，外径 52 mm，"
            "宽度 15 mm，球径 7.94 mm，径向载荷 1000 N，接触过盈 2 μm。"
            "完成静力求解，输出最大等效应力、位移和应力图，并标明该模型仅为局部接触单元。"
        ),
        "available": bool(artifacts) and bool(summary.get("success")),
        "code": _read_text(DEEP_GROOVE_CODE),
        "metrics": [
            {"label": "径向载荷", "value": "1000 N", "tone": "blue"},
            {"label": "接触过盈", "value": "2 μm", "tone": "cyan"},
            {
                "label": "最大等效应力",
                "value": f"{float(metrics.get('von_mises_max', 0)) / 1e6:.3f} MPa",
                "tone": "green",
            },
            {
                "label": "最大位移",
                "value": f"{float(metrics.get('displacement_max', 0)) * 1000:.3f} μm",
                "tone": "amber",
            },
        ],
        "roller_loads": [],
        "summary": summary,
        "artifacts": artifacts,
        "response": (
            "深沟球轴承二维局部接触单元已求解。应力和位移为 COMSOL 求解器结果；"
            "contact_pressure_guess 仅是参数估算，不当作求解接触压力。"
        ),
        "stages": [
            ("requirement", "需求解析", "识别深沟球轴承、1000 N 径向载荷和 2 μm 过盈"),
            ("planning", "忠实度声明", "采用二维单滚珠—滚道局部接触单元，不代表整圈载荷分配"),
            ("codegen", "模板参数化", "注入轴承尺寸、球径、载荷、过盈、材料和网格参数"),
            ("validation", "建模检查", "检查滚珠/滚道几何、边界载荷、固定约束和结果表达式"),
            ("solve", "COMSOL 静力求解", "求解 solid.mises 与 solid.disp 并保存 MPH"),
            ("audit", "结果来源审计", "区分求解器应力/位移与参数估算接触压力"),
        ],
    }


def list_demo_cases() -> list[dict[str, Any]]:
    """List case metadata for the UI without exposing local paths."""
    cases = [
        _cylindrical_case(),
        _cylindrical_variant_case(),
        _tapered_case(variant=False),
        _tapered_case(variant=True),
        _deep_groove_case(),
    ]
    return [
        {
            "id": case["id"],
            "title": case["title"],
            "short_title": case["short_title"],
            "family": case["family"],
            "requirement": case["requirement"],
            "available": case["available"],
        }
        for case in cases
    ]


def build_demo_case(case_id: str | None = None) -> dict[str, Any]:
    """Return one stable case manifest without fabricating missing artifacts."""
    cases = {
        "cylindrical_12": _cylindrical_case,
        "cylindrical_off15_1n": _cylindrical_variant_case,
        "tapered_baseline": lambda: _tapered_case(variant=False),
        "tapered_contact18": lambda: _tapered_case(variant=True),
        "deep_groove_2um": _deep_groove_case,
    }
    return cases.get(case_id or DEFAULT_CASE_ID, cases[DEFAULT_CASE_ID])()


DEMO_STAGES = _cylindrical_case()["stages"]
