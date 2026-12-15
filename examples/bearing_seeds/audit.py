"""Independent, fixed-input reference checks. SI, line forces per metre of axial length."""

from math import isfinite, log, pi, sqrt


def check_case(case, v):
    if not all(isfinite(x) for x in v.values()):
        raise ValueError("nonfinite solver result")
    checks = {}

    def compare(key, actual, expected, tol, scale=None):
        error = abs(actual - expected) / (abs(expected) if scale is None else scale)
        checks[key] = dict(
            actual=actual, reference=expected, relative_error=error, limit=tol, passed=error <= tol
        )

    if case == "roller":
        # Entire full-width line load from a half-domain displacement reaction.
        load = -2 * v["drive_reaction"]
        if min(load, v["moment"], v["normal"]) <= 0:
            raise ValueError("missing compressive contact")
        effective_modulus = 210e9 / (2 * (1 - 0.3**2))
        a = sqrt(4 * load * 0.005 / (pi * effective_modulus))
        compare("drive_m", v["drive_y"], -3e-6, 1e-5)
        compare("support_N_per_m", 2 * v["base_reaction"], load, 0.002)
        compare("contact_N_per_m", 2 * v["normal"], load, 0.005)
        compare("Hertz_peak_Pa", v["peak"], 2 * load / (pi * a), 0.05)
        # Second moment of the semi-elliptic pressure profile equals F*a^2/4.
        compare("Hertz_equivalent_half_width_m", 2 * sqrt(v["moment"] / v["normal"]), a, 0.05)
    elif case == "assembly":
        load = v["drive_y_force"]
        if load <= 0:
            raise ValueError("wrong direction of applied reaction")
        compare("drive_m", v["drive_y"], 1e-5, 1e-5)
        compare("support_y", v["base_y_force"], -load, 0.01)
        compare("support_x", v["base_x_force"], 0, 0.005, load)
        compare("drive_x", v["drive_x_force"], 0, 0.005, load)
        compare("stabilization_upper_bound", v["spring_abs"], 0, 0.001, load)
        for side, sign in [("in", 1), ("out", -1)]:
            forces = [v[f"face{side}{i}_Npm"] for i in range(8)]
            total = sum(v[f"face{side}{i}_y"] for i in range(8))
            compare(side + "_transfer", total, sign * load, 0.02)
            compare(side + "_symmetry", forces[1], forces[3], 0.03, load)
            compare(side + "_unloaded", sum(abs(forces[i]) for i in [0, 4, 5, 6, 7]), 0, 0.02, load)
            if not forces[2] > max(forces[1], forces[3]) or min(forces[1], forces[3]) <= 0:
                raise ValueError("incorrect loaded zone")
        for i in range(8):
            compare(f"roller_{i}_balance", v[f"facein{i}_Npm"], v[f"faceout{i}_Npm"], 0.01, load)
    elif case == "ring":
        a, b, h, p = 0.020, 0.027, 0.009, 20e6
        const = p * a * a / (b * b - a * a)
        for tag, r in (("inner", a), ("outer", b)):
            hoop = const * (1 + b * b / r**2)
            radial = const * (1 - b * b / r**2)
            compare(tag + "_area_m2", v[tag + "_area"], pi * r * h / 2, 0.001)
            compare(tag + "_hoop_Pa", v[tag + "_hoop"], hoop, 0.005)
            compare(tag + "_ur_m", v[tag + "_ur"], r * (hoop - 0.3 * radial) / 210e9, 0.002)
        for axis in "xy":
            compare("reaction_" + axis + "_N", v["reaction_" + axis], -p * a * h, 0.002)
    elif case == "thermal":
        q = 2 * pi * 0.018 * 46 * 40 / log(0.04 / 0.035)
        for tag, r, temp, flux in (("inner", 0.035, 353.15, -q), ("outer", 0.04, 313.15, q)):
            compare(tag + "_area_m2", v[tag + "_area"], 2 * pi * r * 0.018, 0.001)
            compare(tag + "_T_K", v[tag + "_T"], temp, 1e-6)
            compare(tag + "_heat_W", v[tag + "_heat"], flux, 0.005)
        compare("energy_balance_W", v["inner_heat"] + v["outer_heat"], 0, 0.001, q)
    else:
        raise ValueError(case)
    return checks


def mesh_checks(case, coarse, fine):
    keys = {
        "roller": ["normal", "peak", "moment"],
        "ring": ["inner_ur", "outer_ur", "inner_hoop", "outer_hoop"],
        "thermal": ["inner_heat", "outer_heat"],
        "assembly": ["drive_y_force", "facein2_Npm", "faceout2_Npm"],
    }[case]
    limit = {"roller": 0.02, "ring": 0.002, "thermal": 0.002, "assembly": 0.03}[case]
    result = {}
    for key in keys:
        error = abs(coarse[key] / fine[key] - 1)
        result[key] = dict(relative_change=error, limit=limit, passed=error <= limit)
    return result
