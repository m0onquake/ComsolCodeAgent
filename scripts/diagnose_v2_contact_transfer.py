"""Read a saved P0 solution and record contact/guidance transfer without solving."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path

import mph


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.checkpoint.resolve()
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    client = mph.start(cores=4, version="6.2")
    model = client.load(source)
    result = model.java.result()
    dataset = "transfer_" + uuid.uuid4().hex[:12]
    result.dataset().create(dataset, "Solution")
    result.dataset(dataset).set("solution", "sol1")
    records = []

    def evaluate(selection: str, expression: str, kind: str = "IntSurface") -> None:
        tag = "probe_" + uuid.uuid4().hex[:12]
        item = {"selection": selection, "expression": expression, "kind": kind}
        try:
            result.numerical().create(tag, kind)
            node = result.numerical(tag)
            node.selection().named(selection)
            node.set("data", dataset)
            node.set("solnum", "1")
            node.set("expr", expression)
            item["values"] = [[float(x) for x in row] for row in node.getReal()]
        except Exception as error:
            item["error"] = str(error)
        finally:
            result.numerical().remove(tag)
        records.append(item)

    try:
        component = model.java.component("comp1")
        guidance = component.physics("solid").feature("spring_inner_ring_guidance")
        stiffness = [str(x) for x in guidance.getStringArray("kPerArea")]
        for axis, k in zip(("u", "v", "w"), stiffness, strict=True):
            evaluate("geom1_inner_ring_bnd", f"({k})*{axis}/1[N]")
        for axis in ("u", "v", "w"):
            evaluate("geom1_inner_ring_dom", f"{axis}/1[m]", "MaxVolume")
        for axis in ("x", "y", "z"):
            evaluate("sel_outer_support_surface", f"solid.RF{axis}/1[N]")
        selections = {}
        for selection in ("sel_inner_raceway_contact", "sel_outer_raceway_contact"):
            selections[selection] = [int(x) for x in component.selection(selection).entities(2)]
            for expression in ("x/1[m]", "y/1[m]", "nx", "ny"):
                for kind in ("MinSurface", "MaxSurface"):
                    evaluate(selection, expression, kind)
        count = int(float(model.parameter("roller_count")))
        for n in range(1, count + 1):
            for side in ("inner", "outer"):
                selection = f"sel_roller_{n}_{side}_contact"
                selections[selection] = [int(x) for x in component.selection(selection).entities(2)]
                evaluate(selection, "1", "IntSurface")
                evaluate(selection, "(solid.sx*nx+solid.sxy*ny+solid.sxz*nz)/1[N]")
                evaluate(selection, "(solid.sxy*nx+solid.sy*ny+solid.syz*nz)/1[N]")
                evaluate(selection, f"abs(solid.Tn_cp_all_rollers_{side})/1[N]")
        payload = {
            "kind": "read_only_contact_transfer_diagnostic",
            "source": str(source),
            "source_sha256": source_hash,
            "source_unchanged": hashlib.sha256(source.read_bytes()).hexdigest() == source_hash,
            "solution": "sol1",
            "solution_number": 1,
            "dataset": dataset,
            "guidance_k_per_area": stiffness,
            "selections": selections,
            "evaluations": records,
            "solves_performed": 0,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({"output": str(args.output), "evaluations": len(records)}))
    finally:
        client.remove(model)
        client.clear()


if __name__ == "__main__":
    main()
