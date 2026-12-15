"""Run one isolated benchmark twice, and re-read both MPH files in a clean process."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from . import audit, models


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path, report):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    tmp.replace(path)


def solve(client, root, case, fine):
    model = client.create("bearing_" + case + "_" + uuid.uuid4().hex)
    try:
        m = model.java
        models.build(m, case, fine)
        model.save(root / "configured.mph")
        start = monotonic()
        model.solve()
        info = models.inspect_solution(m, case)
        info["solve_seconds"] = monotonic() - start
        vals = models.evaluate(m, case)
        models.export_field(m, case, root / "field.png")
        model.save(root / "solved.mph")
        info.update(measured=vals, checks=audit.check_case(case, vals))
        dump(root / "measurements.json", info)
    except Exception:
        model.save(root / "diagnostic.mph")
        raise
    finally:
        client.remove(model)


def reopen(client, root, case):
    prev = json.loads((root / "measurements.json").read_text())
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        copy = Path(scratch) / (uuid.uuid4().hex + ".mph")
        shutil.copyfile(root / "solved.mph", copy)
        model = client.load(copy)
        try:
            info = models.inspect_solution(model.java, case)
            if any(val != prev[key] for key, val in info.items()):
                raise ValueError("model metadata changed")
            vals = models.evaluate(model.java, case)
            for key, ref in prev["measured"].items():
                if not math.isclose(vals[key], ref, rel_tol=1e-7, abs_tol=1e-12):
                    raise ValueError(f"{key} mismatch after reopening")
            dump(
                root / "reopened.json",
                dict(info, measured=vals, checks=audit.check_case(case, vals)),
            )
        finally:
            client.remove(model)


def worker(out, case, stage):
    import mph

    client = mph.start(version="6.2", cores=2)
    try:
        dump(
            out / (stage + "_runtime.json"),
            dict(mph=mph.__version__, comsol=client.version, cores=2),
        )
        for level in ("coarse", "fine"):
            root = out / level
            if stage == "solve":
                root.mkdir()
                solve(client, root, case, level == "fine")
            else:
                reopen(client, root, case)
    finally:
        client.clear()


def launch(out, case, stage, timeout):
    logpath = out / (stage + ".log")
    with logpath.open("w") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-u",
                "-m",
                "examples.bearing_seeds.run",
                case,
                "--worker",
                str(out),
                "--stage",
                stage,
            ],
            start_new_session=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            code = proc.wait(timeout=timeout)
        except BaseException:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            raise
    if code:
        raise RuntimeError(logpath.read_text()[-1800:])


def run(out, case):
    source = Path(__file__).parent
    started = monotonic()
    names = ["models.py", "run.py", "audit.py"]
    if case == "assembly":
        names.append("assembly.py")
    report = dict(
        schema="bearing-component-benchmark/1",
        run_id=out.name,
        case=case,
        started=datetime.now(UTC).isoformat(),
        passed=False,
        promotion_eligible=False,
        git=subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        or "unversioned",
        sources={name: sha(source / name) for name in names},
    )
    try:
        for stage, timeout in (("solve", 420), ("reopen", 150)):
            report["stage"] = stage
            dump(out / "audit.json", report)
            launch(out, case, stage, timeout)
        results = {}
        for level in ("coarse", "fine"):
            for name in ("measurements", "reopened"):
                entry = json.loads((out / level / (name + ".json")).read_text())
                results[level + "_" + name] = entry
        low, high = results["coarse_measurements"], results["fine_measurements"]
        changes = audit.mesh_checks(case, low["measured"], high["measured"])
        report.update(results=results, mesh=changes, stage="audit")
        report["passed"] = (
            high["elements"] > low["elements"] > 0
            and all(x["passed"] for x in changes.values())
            and all(x["passed"] for r in results.values() for x in r["checks"].values())
            and all(sha(source / n) == h for n, h in report["sources"].items())
        )
    except BaseException as exc:
        report["failure"] = {"type": type(exc).__name__, "detail": traceback.format_exc()}
        raise
    finally:
        report["elapsed_seconds"] = monotonic() - started
        report["artifacts"] = {
            str(p.relative_to(out)): sha(p)
            for p in out.rglob("*")
            if p.is_file() and p.name != "audit.json"
        }
        dump(out / "audit.json", report)
    print("benchmark passed:", report["passed"])
    if not report["passed"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=models.CASES)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--stage", choices=["solve", "reopen"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.case, args.stage)
        return
    base = Path("reports/bearing_seeds").resolve()
    base.mkdir(exist_ok=True, parents=True)
    with (base / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = base / (args.case + "_" + uuid.uuid4().hex)
        out.mkdir()
        print(out, flush=True)
        run(out, args.case)


if __name__ == "__main__":
    main()
