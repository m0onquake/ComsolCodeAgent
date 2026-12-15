"""Eight rollers between elastic rings, plane strain, imposed +Y translation."""

from math import cos, pi, sin

from .models import boundary, box, named, steel


def build_assembly(c, g):
    from jpype import JInt

    for ring, outer, inner in (("hub", "22[mm]", "15[mm]"), ("housing", "32.5[mm]", "28[mm]")):
        for tag, r in (("a", outer), ("b", inner)):
            cyl = g.create(ring + tag, "Circle")
            cyl.set("r", r)
        cut = g.create(ring, "Difference")
        cut.selection("input").set([ring + "a"])
        cut.selection("input2").set([ring + "b"])
    for i in range(8):
        d = g.create("roller" + str(i), "Circle")
        d.set("r", "3[mm]")
        d.set("pos", [0.025 * cos(i * pi / 4), 0.025 * sin(i * pi / 4)])
        d.set("rot", str(45 * i + 45))
    g.feature("fin").set("action", "assembly")
    g.feature("fin").set("createpairs", False)
    g.run()

    def ball(tag, x, y, r, dim=1):
        b = c.selection().create(tag, "Ball")
        b.set("entitydim", JInt(dim))
        b.set("condition", "inside")
        b.set("posx", float(x))
        b.set("posy", float(y))
        b.set("r", r)
        return set(map(int, b.entities()))

    rollers = set()
    faces = {"in": set(), "out": set()}
    for i in range(8):
        cx, cy = cos(i * pi / 4), sin(i * pi / 4)
        ids = ball(f"disk{i}", 0.025 * cx, 0.025 * cy, 0.00301)
        rollers.update(ids)
        for side, rad in [("in", 0.022), ("out", 0.028)]:
            tags = ball(f"hit{side}{i}", rad * cx, rad * cy, 0.0026) & ids
            named(c, f"face{side}{i}", 1, tags, 1)
            faces[side].update(tags)
    named(c, "rolling", 1, rollers, 32)
    bore = ball("bore", 0, 0, 0.01501)
    inner = ball("innerWall", 0, 0, 0.02201) - bore - rollers
    outer = ball("outerWall", 0, 0, 0.02801) - bore - inner - rollers
    named(c, "support", 1, box(c, "edges", 1) - inner - outer - bore - rollers, 4)
    steel(c)
    for side, wall in (("in", inner), ("out", outer)):
        named(c, "race" + side, 1, wall, 4)
        named(c, "teeth" + side, 1, faces[side], 8)
        pair = c.pair().create("p" + side, "Contact")
        pair.manualSelection(True)
        pair.source().named("race" + side)
        pair.destination().named("teeth" + side)
    c.physics().create("solid", "SolidMechanics", "geom1")
    solid = c.physics("solid")
    boundary(solid, "base", "Fixed", 1, "support")
    drive = boundary(solid, "drive", "Displacement1", 1, "bore")
    drive.set("Direction", ["1", "1", "0"])
    drive.set("U0", ["0", "push", "0"])
    # Seed each disk halfway along the imposed radial approach. Weak radial
    # springs and stiffer tangential guides regularize free spin and drift.
    for i in range(8):
        cx, cy = cos(i * pi / 4), sin(i * pi / 4)
        domain = f"start{i}"
        if len(ball(domain, 0.025 * cx, 0.025 * cy, 0.00301, 2)) != 1:
            raise ValueError(domain)
        init = boundary(solid, f"seed{i}", "init", 2, domain)
        init.set("u", [f"{0.5 * cx * cy}*push", f"{0.5 * cy * cy}*push", "0"])
    var = c.variable().create("guide")
    var.set("ang0", "round(atan2(Y,X)*4/pi)*pi/4")
    var.set("gxx", "ks*(1+100*sin(ang0)^2)")
    var.set("gyy", "ks*(1+100*cos(ang0)^2)")
    var.set("gxy", "-100*ks*sin(ang0)*cos(ang0)")
    spring = boundary(solid, "spr", "SpringFoundation1", 1, "rolling")
    spring.set("kPerArea", ["gxx", "gxy", "0", "gxy", "gyy", "0", "0", "0", "ks"])
    for side in ("in", "out"):
        solid.create("cnt" + side, "Contact", 1)
        contact = solid.feature("cnt" + side)
        contact.set("pairs", ["p" + side])
        contact.set("ContactMethodCtrl", "Penalty")
        contact.set("zeroInitGap", False)
    named(c, "patches", 1, faces["in"] | faces["out"], 16)


def measure(read):
    read("drive_y", "AvLine", "bore", "v")
    for d in ("x", "y"):
        read("drive_" + d + "_force", "IntLine", "bore", "solid.RF" + d)
        read("base_" + d + "_force", "IntLine", "support", "solid.RF" + d)
    read("spring_abs", "IntLine", "rolling", "sqrt((gxx*u+gxy*v)^2+(gxy*u+gyy*v)^2)")
    for i in range(8):
        for side in ("in", "out"):
            tag = f"face{side}{i}"
            read(tag + "_Npm", "IntLine", tag, "solid.Tn")
            read(tag + "_y", "IntLine", tag, "-solid.Tn*ny")
