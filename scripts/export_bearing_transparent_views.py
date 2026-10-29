"""Add display-only transparency to fresh copies of solved bearing models."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from comsol_agent.tools.comsol.client import COMSOLClient
from comsol_agent.v2.domains.bearing.results import evaluate_target_results


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument(
        "--output-root", type=Path, default=Path("reports/bearing_transparent_views")
    )
    args = parser.parse_args()
    case = next(
        c
        for c in json.loads(Path("docs/v2/model_cases.json").read_text())["cases"]
        if c["id"] == args.case
    )
    original = Path(case["framework_reproduction"]["solved_mph"]).resolve()
    expected = case["framework_reproduction"]["solved_mph_sha256"]
    assert digest(original) == expected, "original solved model hash changed"
    output = (args.output_root / args.case / uuid4().hex[:8]).resolve()
    output.mkdir(parents=True, exist_ok=False)
    client = COMSOLClient.get_instance()
    try:
        client.start(cores=4, version="6.2", port=0)
        handle = client.load(original)
        java = handle.java_model
        comp = java.component("comp1")
        tags = [str(tag) for tag in comp.selection().tags()]
        selections = {
            tag: [int(n) for n in comp.selection(tag).entities()]
            for tag in tags
            if tag.endswith("_dom")
        }
        (output / "domain_selections.json").write_text(json.dumps(selections, indent=2))
        before = evaluate_target_results(
            java,
            dataset="v2_target_solution",
            target_load_n=case["specification"]["target_radial_load_n"],
        )
        cage = selections["geom1_cage_dom"]
        outer = selections["geom1_outer_ring_dom"]
        bodies = set(cage + outer + selections["geom1_inner_ring_dom"])
        for index in range(1, case["specification"]["roller_count"] + 1):
            bodies.update(selections[f"geom1_roller_{index}_dom"])
        plots = []
        for tag, outer_transparency in (
            ("pg_cage_transparent", 0.0),
            ("pg_internal_visible", 0.88),
        ):
            java.result().create(tag, "PlotGroup3D")
            group = java.result(tag)
            group.label(
                "Cage 92% transparent"
                if outer_transparency == 0
                else "Internal rollers - cage and outer ring transparent"
            )
            group.set("data", "v2_target_solution")
            group.set("solnum", str(before["solution_number"]))
            group.set("titletype", "manual")
            group.set("title", f"{args.case}: transparent cage, opaque roller stress (Pa)")
            for feature, domains, transparency in (
                ("opaque", sorted(bodies - set(cage) - set(outer)), 0.0),
                ("cage", cage, 0.92),
                ("outer", outer, outer_transparency),
            ):
                group.create(feature, "Volume")
                plot = group.feature(feature)
                plot.set("expr", "solid.mises")
                plot.create("domains", "Selection")
                plot.feature("domains").selection().set(domains)
                if feature != "opaque":
                    plot.set("coloring", "uniform")
                    plot.set("color", "gray")
                    plot.set("colorlegend", "off")
                else:
                    plot.set("rangecoloractive", "on")
                    plot.set("rangecolormin", "0")
                    plot.set("rangecolormax", str(before["stress"]["value"]))
                if transparency:
                    plot.create("transparency", "Transparency")
                    plot.feature("transparency").set("transparency", transparency)
            group.run()
            export = "img_" + tag
            java.result().export().create(export, "Image3D")
            image = java.result().export(export)
            image.set("plotgroup", tag)
            image.set("pngfilename", str(output / (tag + ".png")))
            image.run()
            plots.append({"tag": tag, "png": str(output / (tag + ".png"))})
        after = evaluate_target_results(
            java,
            dataset="v2_target_solution",
            target_load_n=case["specification"]["target_radial_load_n"],
        )
        for field in ("stress", "displacement"):
            assert before[field]["value"] == after[field]["value"], "display changed target result"
        saved = output / "solved_transparent.mph"
        handle.mph_model.save(str(saved))
        assert digest(original) == expected
        report = {
            "original": str(original),
            "original_sha256": expected,
            "copy": str(saved),
            "copy_sha256": digest(saved),
            "plots": plots,
            "results_unchanged": True,
            "solve_performed": False,
            "result": after,
        }
        (output / "display_manifest.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
        print(json.dumps(report, ensure_ascii=False), flush=True)
        client._mph_client.remove(handle.mph_model)
    finally:
        client.stop()


if __name__ == "__main__":
    main()
