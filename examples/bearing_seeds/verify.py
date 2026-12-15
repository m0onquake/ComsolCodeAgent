"""Verify the reviewed release or restore only missing evidence from its local ZIP."""

import argparse
import hashlib
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from comsol_agent.v2.domains.bearing.models import BearingSpec
from comsol_agent.v2.domains.bearing.seed_context import (
    INDEX,
    INDEX_SHA256,
    ROOT,
    component_context,
)
from comsol_agent.v2.memory import MemorySnapshot, QueryCompatibility

from .library import record
from .run import sha

PACK_SHA256 = "6519ade89a1d733ce7319d45b88ceaedf0efe4835f48da924f68f93edcb69020"


def restore(pack: Path, root: Path, snapshot: MemorySnapshot) -> None:
    with pack.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != PACK_SHA256:
            raise ValueError("unexpected archive digest")
        # Never install Python, docs or the memory index from a distribution archive.
        with ZipFile(stream) as archive, tempfile.TemporaryDirectory(dir=root) as work:
            pending = []
            for item in snapshot.records:
                for ref in item.structured["artifacts"]:
                    name = ref["uri"]
                    if not name.startswith("reports/bearing_seeds/"):
                        continue
                    target = root / name
                    if target.resolve() != target:
                        raise ValueError(f"unsafe evidence path: {name}")
                    if target.exists():
                        if sha(target) != ref["sha256"]:
                            raise ValueError(f"existing evidence differs: {name}")
                        continue
                    stage = Path(work) / str(len(pending))
                    with archive.open(name) as source, stage.open("xb") as dest:
                        shutil.copyfileobj(source, dest)
                    if sha(stage) != ref["sha256"]:
                        raise ValueError(f"archive evidence differs: {name}")
                    pending.append((target, stage))
            for target, stage in pending:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.hardlink_to(stage)
            print(f"Restored {len(pending)} missing evidence files.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore-from", type=Path)
    args = parser.parse_args()
    raw = (ROOT / INDEX).read_bytes()
    if hashlib.sha256(raw).hexdigest() != INDEX_SHA256:
        raise ValueError("seed index digest mismatch")
    snapshot = MemorySnapshot.model_validate_json(raw)
    if args.restore_from:
        restore(args.restore_from, ROOT, snapshot)
    for item in snapshot.records:
        case = item.structured["case"]
        report = component_context(
            ROOT,
            case,
            BearingSpec(),
            None,
            QueryCompatibility(comsol_version="6.2", agent_version="2.0"),
        )
        if [r.record_id for r in report.items] != [item.id]:
            raise ValueError(f"{case} retrieval failed: {report.rejected}")
        rebuilt = record((ROOT / item.content_ref).parent)
        if rebuilt.structured != item.structured or rebuilt.provenance != item.provenance:
            raise ValueError(f"{case} audit mismatch")
        print(f"{case}: {item.id} OK (reference only)")


if __name__ == "__main__":
    main()
