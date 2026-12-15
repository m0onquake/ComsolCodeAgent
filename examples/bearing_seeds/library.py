"""Publish only measured benchmark observations to a separate, non-executable V2 corpus."""

import argparse
import ast
import json
from math import isclose
from pathlib import Path
from zipfile import ZipFile

from comsol_agent.v2.contracts import ArtifactRef, SourceRef
from comsol_agent.v2.domains.bearing.retrieval import LocalMemoryReferences
from comsol_agent.v2.memory import (
    HybridRetriever,
    JsonMemoryRepository,
    MemoryCompatibility,
    MemoryGovernance,
    MemoryLayer,
    MemoryProvenance,
    MemoryRecord,
    MemoryStatus,
    MemoryType,
    QueryCompatibility,
    RetrievalQuery,
)

from .audit import check_case, mesh_checks
from .models import CASES
from .run import sha

ROOT = Path(__file__).resolve().parents[2]
SRC = Path(__file__).resolve().parent
DB = SRC / "seed_memory.json"
CARDS = {
    "roller": (
        "滚子与平面滚道 Hertz 线接触。2D 平面应变，直径切面下压，装配对、增广拉格朗日。",
        "models.py:roller",
        "从对称半域反力恢复线载荷，用实际接触压力及二阶矩核验峰值和等效半宽。",
        "局部直滚子近似。不可外推为球接触、有限长端部峰值、整圈载荷或真实游隙。",
    ),
    "ring": (
        "轴承内圈受均匀内压。3D 八分之一对称、开口端、厚壁圆筒 Lamé 应力与位移。",
        "models.py:annulus",
        "按径向坐标投影应力和位移，对照内外壁解析值和两个对称面反力。",
        "已知均匀配合压力。没有轴与套圈相互接触，不能由此推出过盈量、滚动载荷或疲劳寿命。",
    ),
    "thermal": (
        "轴承外圈径向导热。3D 全环稳态，定温内外表面，端面隔热。",
        "models.py:annulus",
        "分别积分内外壁有符号热流，对照圆筒导热热阻和净能量平衡。",
        "常导热系数，无热源。缺少摩擦发热、润滑、对流及热固耦合，不能预测实际温升。",
    ),
    "assembly": (
        "8 滚子圆柱轴承整圈。2D 平面应变，内孔 +Y 位移控制、外圈固定、内外两组接触。",
        "assembly.py:build_assembly",
        "逐滚子积分两侧法向力，检查反力、承载区、稳定弹簧与网格敏感性。",
        "零名义游隙、无保持架、单位轴向长度。仅校核静态载荷传递，不验证局部峰值或三维工况。",
    ),
}


def validate_results(data):
    case = data["case"]
    levels = []
    for level in ("coarse", "fine"):
        original = data["results"][level + "_measurements"]
        reopened = data["results"][level + "_reopened"]
        for info in (original, reopened):
            if (
                info["parameters"] != CASES[case]
                or info["solution"] != "sol1"
                or info["dataset"] != "dset1"
                or info["solnum"] != 1
                or info["stol"] != 1e-5
                or info["elements"] != original["elements"]
            ):
                raise ValueError("model metadata mismatch")
            checks = check_case(case, info["measured"])
            if checks != info["checks"] or not all(c["passed"] for c in checks.values()):
                raise ValueError("physical checks failed")
        x, y = original["measured"], reopened["measured"]
        if x.keys() != y.keys() or not all(
            isclose(x[k], y[k], rel_tol=1e-7, abs_tol=1e-12) for k in x
        ):
            raise ValueError("reloaded solution mismatch")
        levels.append(original)
    low, high = levels
    changes = mesh_checks(case, low["measured"], high["measured"])
    if (
        not high["elements"] > low["elements"] > 0
        or data["mesh"] != changes
        or not all(c["passed"] for c in changes.values())
    ):
        raise ValueError("mesh checks failed")
    return high


def record(out):
    manifest = out / "audit.json"
    data = json.loads(manifest.read_text())
    case = data["case"]
    if (
        data["schema"] != "bearing-component-benchmark/1"
        or data["run_id"] != out.name
        or data["passed"] is not True
        or data["stage"] != "audit"
    ):
        raise ValueError(f"{case}: no successful audit")
    summary, entry, lesson, limit = CARDS[case]
    refs = []

    def include(path, digest):
        rel = path.resolve().relative_to(ROOT)
        if sha(path) != digest:
            raise ValueError(f"Hash mismatch: {rel}")
        refs.append(ArtifactRef(uri=str(rel), sha256=digest).model_dump())

    include(manifest, sha(manifest))
    for file in ("run.py", "models.py", "audit.py") + (
        ("assembly.py",) if case == "assembly" else ()
    ):
        include(SRC / file, data["sources"][file])
    for stage in ("solve", "reopen"):
        runtime = stage + "_runtime.json"
        include(out / runtime, data["artifacts"][runtime])
        include(out / (stage + ".log"), data["artifacts"][stage + ".log"])
        if json.loads((out / runtime).read_text())["comsol"] != "6.2":
            raise ValueError("runtime mismatch")
    for level in ("coarse", "fine"):
        for file in (
            "solved.mph",
            "configured.mph",
            "field.png",
            "measurements.json",
            "reopened.json",
        ):
            include(out / level / file, data["artifacts"][f"{level}/{file}"])
        for kind in ("measurements", "reopened"):
            info = data["results"][level + "_" + kind]
            if info != json.loads((out / level / (kind + ".json")).read_text()):
                raise ValueError("inconsistent audit")
    high = validate_results(data)
    with ZipFile(out / "fine" / "solved.mph") as archive:
        version = archive.read("fileversion").decode().split("COMSOL ")[-1].strip()
        if not version.startswith("6.2."):
            raise ValueError(version)
    return MemoryRecord(
        id="component-" + out.name,
        layer=MemoryLayer.EPISODIC,
        type=MemoryType.OBSERVATION,
        summary=summary + lesson + limit,
        content_ref=str(manifest.relative_to(ROOT)),
        structured=dict(
            case=case,
            entry=entry,
            parameters=high["parameters"],
            checks=high["checks"],
            mesh=data["mesh"],
            use=lesson,
            limitations=limit,
            artifacts=refs,
            source_hashes=data["sources"],
            promotion_eligible=False,
            validation="component_benchmark",
        ),
        provenance=MemoryProvenance(
            run_id=out.name,
            git_commit=data["git"] if data["git"] != "unversioned" else None,
            code_hash=data["sources"][entry.split(":")[0]],
            comsol_version=version,
            agent_version="2.0",
            agent_schema="1.0",
            contract_version=data["schema"],
            producer=SourceRef(kind="benchmark", identifier="bearing-seeds", version="1.0.0"),
        ),
        compatibility=MemoryCompatibility(
            domain="bearing",
            topology_signature="component." + case,
            comsol="==6.2.*",
            agent_api="==2.0",
        ),
    )


def publish(directories, database):
    records = [record(d.resolve()) for d in directories]
    if database.exists():
        raise FileExistsError("Use a fresh seed database")
    governance = MemoryGovernance(JsonMemoryRepository(database))
    for r in records:
        governance.ingest(r)
        item = governance.nominate(r.id)
        print(item.id, item.status, item.executable)


def search(case, db=DB):
    query = RetrievalQuery(
        text=CARDS[case][0],
        domain="bearing",
        topology_signature="component." + case,
        statuses=frozenset({MemoryStatus.CANDIDATE}),
        types=frozenset({MemoryType.OBSERVATION}),
        compatibility=QueryCompatibility(comsol_version="6.2.0.290", agent_version="2.0"),
    )
    hits = (
        HybridRetriever(JsonMemoryRepository(db), reference_validator=LocalMemoryReferences(ROOT))
        .retrieve(query)
        .hits
    )
    return [
        dict(
            id=h.record.id,
            summary=h.record.summary,
            entry=h.record.structured["entry"],
            evidence=h.record.content_ref,
            executable=h.executable,
        )
        for h in hits
        if not h.executable and h.references_checked
    ]


def context(case, db=DB):
    """Return bounded text for the planner. Never load code from retrieved paths."""
    if case not in {"roller", "ring", "thermal"}:
        return []
    hits = search(case, db)
    if not hits:
        return []
    source = (SRC / "models.py").read_text()
    functions = {
        f.name: ast.get_source_segment(source, f)
        for f in ast.parse(source).body
        if isinstance(f, ast.FunctionDef)
    }
    entry = CARDS[case][1].split(":")[1]
    result = []
    for hit in hits:
        if hit["entry"] != CARDS[case][1]:
            continue
        evidence = (ROOT / hit["evidence"]).resolve()
        if not evidence.is_relative_to(ROOT / "reports" / "bearing_seeds"):
            continue
        data = json.loads(evidence.read_text())
        if (
            data["case"] != case
            or data["passed"] is not True
            or data["sources"]["models.py"] != sha(SRC / "models.py")
        ):
            continue
        high = validate_results(data)
        result.append(
            dict(
                **hit,
                role="component_reference_only",
                parameters=high["parameters"],
                checks=high["checks"],
                mesh=data["mesh"],
                snippet=functions[entry],
                call={
                    "roller": "roller(c, g)",
                    "ring": "annulus(c, g, False)",
                    "thermal": "annulus(c, g, True)",
                }[case],
                helpers=["box", "named", "steel", "boundary", "build", "evaluate"],
            )
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DB)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--publish", type=Path, nargs="+")
    group.add_argument("--search", choices=CARDS)
    group.add_argument("--context", choices=CARDS)
    args = parser.parse_args()
    if args.publish:
        publish(args.publish, args.db)
    elif args.context:
        print(json.dumps(context(args.context, args.db), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(search(args.search, args.db), ensure_ascii=False, indent=2))
