"""Original COMSOL 6.2 benchmarks. All geometry coordinates use metres."""

STEEL = {"E0": "210[GPa]", "nu0": "0.30", "rho0": "7850[kg/m^3]"}
CASES = {
    "assembly": {**STEEL, "push": "10[um]", "ks": "1e8[N/m^3]"},
    "roller": {**STEEL, "rollR": "5[mm]", "push": "3[um]", "span": "12[mm]", "depth": "8[mm]"},
    "ring": {**STEEL, "ri": "20[mm]", "ro": "27[mm]", "width": "18[mm]", "pfit": "20[MPa]"},
    "thermal": {
        **STEEL,
        "ri": "35[mm]",
        "ro": "40[mm]",
        "width": "18[mm]",
        "k0": "46[W/(m*K)]",
        "Tin": "353.15[K]",
        "Tout": "313.15[K]",
    },
}


def box(c, tag, dim, **bounds):
    sel = c.selection().create(tag, "Box")
    from jpype import JInt

    sel.set("entitydim", JInt(dim))
    sel.set("condition", "inside")
    for key, value in bounds.items():
        sel.set(key, value)
    return {int(i) for i in sel.entities()}


def named(c, tag, dim, ids, count):
    if len(ids) != count:
        raise ValueError(f"{tag}: expected {count}, got {ids}")
    sel = c.selection().create(tag, "Explicit")
    sel.geom("geom1", dim)
    sel.set(sorted(ids))


def boundary(phys, tag, kind, dim, sel):
    phys.create(tag, kind, dim)
    node = phys.feature(tag)
    node.selection().named(sel)
    return node


def steel(c, heat=False):
    mat = c.material().create("steel", "Common")
    mat.selection().all()
    props = mat.propertyGroup("def")
    props.set("youngsmodulus", "E0")
    props.set("poissonsratio", "nu0")
    props.set("density", "rho0")
    if heat:
        props.set("thermalconductivity", "k0")
        props.set("heatcapacity", "460[J/(kg*K)]")


def roller(c, g):
    # Right half of the loaded lower semicylinder. The diameter cut is driven.
    disk = g.create("roller", "Circle")
    disk.set("r", "rollR")
    disk.set("pos", ["0", "rollR"])
    disk.set("angle", "90")
    disk.set("rot", "270")
    race = g.create("race", "Rectangle")
    race.set("size", ["span", "depth"])
    race.set("pos", ["0", "-depth"])
    g.feature("fin").set("action", "assembly")
    g.feature("fin").set("createpairs", False)
    g.run()
    left = box(c, "left", 1, xmax="1e-8")
    top = box(c, "top", 1, ymin="rollR-1e-8[m]")
    bottom = box(c, "bottom", 1, ymax="-depth+1e-8[m]")
    flat = box(c, "flat", 1, ymin="-1e-8", ymax="1e-8")
    arc = box(c, "upper", 1, ymin="-1e-8") - left - top - flat
    named(c, "roller_arc", 1, arc, 1)
    if [len(s) for s in (left, top, bottom, flat)] != [2, 1, 1, 1]:
        raise ValueError(f"contact boundary mismatch: {left}, {top}, {bottom}, {flat}")
    steel(c)
    pair = c.pair().create("p1", "Contact")
    pair.manualSelection(True)
    pair.source().named("roller_arc")
    pair.destination().named("flat")
    c.physics().create("solid", "SolidMechanics", "geom1")
    solid = c.physics("solid")
    boundary(solid, "sym", "SymmetrySolid", 1, "left")
    boundary(solid, "base", "Fixed", 1, "bottom")
    drive = boundary(solid, "drive", "Displacement1", 1, "top")
    drive.set("Direction", ["0", "1", "0"])
    drive.set("U0", ["0", "-push", "0"])
    solid.create("cnt", "Contact", 1)
    contact = solid.feature("cnt")
    contact.set("pairs", ["p1"])
    contact.set("ContactMethodCtrl", "AugmentedLagrange")
    contact.set("zeroInitGap", False)
    if len(box(c, "touch", 0, xmax="1e-8", ymin="-1e-8", ymax="1e-8")) != 2:
        raise ValueError("assembly requires two coincident, distinct endpoints")


def annulus(c, g, heat):
    for tag, r in (("blank", "ro"), ("bore", "ri")):
        cyl = g.create(tag, "Cylinder")
        cyl.set("r", r)
        cyl.set("h", "width" if heat else "width/2")
    cut = g.create("cut", "Difference")
    cut.selection("input").set(["blank"])
    cut.selection("input2").set(["bore"])
    if not heat:
        block = g.create("sector", "Block")
        block.set("size", ["2*ro", "2*ro", "width"])
        part = g.create("part", "Intersection")
        part.selection("input").set(["cut", "sector"])
    g.run()
    ends = box(c, "end0", 2, zmax="1e-8") | box(
        c, "end1", 2, zmin=("width" if heat else "width/2") + "-1e-8[m]"
    )
    planes = set()
    if not heat:
        planes = box(c, "sx0", 2, xmax="1e-8") | box(c, "sy0", 2, ymax="1e-8")
    sides = box(c, "surfaces", 2) - ends - planes
    inner = (
        box(
            c,
            "near",
            2,
            **{
                a + b: ("-" if b == "min" else "") + "(ri+1e-8[m])"
                for a in "xy"
                for b in ("min", "max")
            },
        )
        & sides
    )
    named(c, "inner", 2, inner, 4 if heat else 1)
    named(c, "outer", 2, sides - inner, 4 if heat else 1)
    steel(c, heat)
    if heat:
        c.physics().create("ht", "HeatTransfer", "geom1")
        for tag, temp in [("inner", "Tin"), ("outer", "Tout")]:
            boundary(c.physics("ht"), "bc_" + tag, "TemperatureBoundary", 2, tag).set("T0", temp)
    else:
        c.physics().create("solid", "SolidMechanics", "geom1")
        solid = c.physics("solid")
        for tag in ("sx0", "sy0", "end0"):
            boundary(solid, "sym_" + tag, "SymmetrySolid", 2, tag)
        load = boundary(solid, "fit", "BoundaryLoad", 2, "inner")
        load.set("FperArea", ["pfit*x/ri", "pfit*y/ri", "0"])


def build(m, case, fine):
    for key, val in CASES[case].items():
        m.param().set(key, val)
    m.component().create("comp1", True)
    c = m.component("comp1")
    dim = 2 if case in {"roller", "assembly"} else 3
    c.geom().create("geom1", dim)
    g = c.geom("geom1")
    g.lengthUnit("m")
    if case == "assembly":
        from .assembly import build_assembly

        build_assembly(c, g)
    elif case == "roller":
        roller(c, g)
    else:
        annulus(c, g, case == "thermal")
    c.mesh().create("mesh1")
    mesh = c.mesh("mesh1")
    mesh.create("free", "FreeTri" if dim == 2 else "FreeTet")
    size = mesh.feature("size")
    size.set("custom", "on")
    size.set("hmax", ("0.45[mm]" if dim == 2 else ("1[mm]" if fine else "1.8[mm]")))
    size.set("hmin", "0.5[um]" if dim == 2 else "0.1[mm]")
    if dim == 2:
        size.set("hgrad", 1.12 if case == "roller" else 1.3)
        local = mesh.feature("free").create("local", "Size")
        local.selection().named("touch" if case == "roller" else "patches")
        local.set("custom", "on")
        local.set("hmaxactive", True)
        local.set(
            "hmax",
            ("1[um]" if fine else "2[um]")
            if case == "roller"
            else ("20[um]" if fine else "35[um]"),
        )
    mesh.run()
    m.study().create("std1")
    m.study("std1").create("stat", "Stationary")
    m.study("std1").createAutoSequences("sol")
    stat = m.sol("sol1").feature("s1")
    stat.set("stol", 1e-5)
    print("mesh", mesh.stat().getNumElem(), "solver", stat.getDouble("stol"), flush=True)


def evaluate(m, case):
    vals = {}

    def read(key, kind, selection, expr):
        nodes = m.result().numerical()
        if key in nodes.tags():
            nodes.remove(key)
        node = nodes.create(key, kind)
        node.set("data", "dset1")
        node.selection().named(selection)
        node.set("expr", [expr])
        raw = node.getReal()
        if len(raw) != 1 or len(raw[0]) != 1:
            raise ValueError(f"{key} must return one value")
        vals[key] = float(raw[0][0])
        print(key, vals[key], flush=True)

    if case == "assembly":
        from .assembly import measure

        measure(read)
    elif case == "roller":
        read("drive_y", "AvLine", "top", "v/1[m]")
        read("drive_reaction", "IntLine", "top", "solid.RFy")
        read("base_reaction", "IntLine", "bottom", "solid.RFy")
        read("normal", "IntLine", "flat", "solid.Tn")
        read("peak", "MaxLine", "flat", "solid.Tn")
        read("moment", "IntLine", "flat", "x^2*solid.Tn")
    else:
        for tag in ("inner", "outer"):
            read(tag + "_area", "IntSurface", tag, "1")
            if case == "thermal":
                read(tag + "_T", "AvSurface", tag, "T")
                read(tag + "_heat", "IntSurface", tag, "ht.tfluxx*nx+ht.tfluxy*ny+ht.tfluxz*nz")
            else:
                read(tag + "_ur", "AvSurface", tag, "(x*u+y*v)/sqrt(x^2+y^2)")
                read(
                    tag + "_hoop",
                    "AvSurface",
                    tag,
                    "(y^2*solid.sx+x^2*solid.sy-2*x*y*solid.sxy)/(x^2+y^2)",
                )
        if case == "ring":
            read("reaction_x", "IntSurface", "sx0", "solid.RFx")
            read("reaction_y", "IntSurface", "sy0", "solid.RFy")
    return vals


def export_field(m, case, path):
    from PIL import Image

    pg = m.result().create(
        "seed_field", "PlotGroup2D" if case in {"roller", "assembly"} else "PlotGroup3D"
    )
    pg.set("data", "dset1")
    pg.label("Temperature (K)" if case == "thermal" else "Von Mises stress (MPa)")
    field = pg.create("field", "Surface")
    field.set("expr", "T" if case == "thermal" else "solid.mises")
    field.set("unit", "K" if case == "thermal" else "MPa")
    pg.run()
    exports = m.result().export()
    node = exports.create("seed_png", "Image2D")
    node.set("plotgroup", "seed_field")
    node.set("pngfilename", str(path))
    node.run()
    exports.remove("seed_png")
    with Image.open(path) as img:
        if len(set(img.convert("RGB").resize((100, 100)).getdata())) < 12:
            raise ValueError("empty plot")


def inspect_solution(m, case):
    sol = m.sol("sol1")
    dataset = m.result().dataset("dset1")
    if sol.isEmpty() or str(dataset.getString("solution")) != "sol1":
        raise ValueError("wrong or empty solution")
    params = {k: str(m.param().get(k)) for k in CASES[case]}
    if params != CASES[case]:
        raise ValueError(f"specification mismatch: {params}")
    tol = sol.feature("s1").getDouble("stol")
    if tol != 1e-5:
        raise ValueError("unexpected solver tolerance")
    comp = m.component("comp1")
    count = int(comp.mesh("mesh1").stat().getNumElem())
    return dict(
        parameters=params, solution="sol1", dataset="dset1", solnum=1, stol=tol, elements=count
    )
