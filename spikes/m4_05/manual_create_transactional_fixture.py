"""Create a new transaction-safe M4 disposable fixture in ADS."""

from __future__ import annotations

import gc
import hashlib
import json
import os
import stat
import threading
from pathlib import Path

from keysight.ads import de
from keysight.ads.de import db_uu

LIVE_ROOT = Path("/home/userone/.local/share/ads-bridge/live")
EXPECTED_ACTIVE_WORKSPACE = LIVE_ROOT / "r0-04-20260815-a1_wrk"
WORKSPACE = LIVE_ROOT / "m4-06-20260816-a1_wrk"
FUTURE_BASELINE = LIVE_ROOT / "m4-06-20260816-a1-baseline_wrk"
LIBRARY = "M4SdkFixture_lib"
CELL = "ParameterMutation"
VIEW = "schematic"
DESIGN_NAME = f"{LIBRARY}:{CELL}:{VIEW}"
INSTANCE = "R1"
PARAMETER = "R"
BASELINE_VALUE = "1 kOhm"


def _validate_live_root() -> None:
    """Reject an unexpected live root before any ADS or filesystem creation."""

    metadata = LIVE_ROOT.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeError("M4 live root is not a safe directory")
    if metadata.st_uid != os.getuid():
        raise RuntimeError("M4 live root has the wrong owner")


def _tree_digest(root: Path) -> str:
    """Hash regular files in one link-free disposable workspace tree."""

    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise RuntimeError("new M4 fixture unexpectedly contains a symbolic link")
        if not stat.S_ISREG(metadata.st_mode):
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


_validate_live_root()
if not de.workspace_is_open():
    raise RuntimeError("the fixed old disposable workspace is not open")
original_workspace = Path(str(de.active_workspace().path))
if original_workspace != EXPECTED_ACTIVE_WORKSPACE:
    raise RuntimeError("refusing to leave a workspace other than the fixed old disposable")
if os.path.lexists(WORKSPACE) or os.path.lexists(FUTURE_BASELINE):
    raise RuntimeError("the new fixture or its future baseline path already exists")

workspace_created = False
try:
    de.close_workspace()
    workspace = de.create_workspace(str(WORKSPACE))
    workspace_created = True
    workspace.open()
    library_path = WORKSPACE / LIBRARY
    de.create_new_library(LIBRARY, library_path)
    workspace.add_library(LIBRARY, library_path, de.LibraryMode.NON_SHARED)

    design = db_uu.create_schematic(DESIGN_NAME)
    with db_uu.Transaction(design, "Create M4 typed SDK fixture") as transaction:
        resistor = design.add_instance(("ads_rflib", "R", "symbol"), (0.0, 0.0), name=INSTANCE)
        resistor.parameters[PARAMETER].value = BASELINE_VALUE
        transaction.commit()
    value_after_commit = str(resistor.parameters[PARAMETER].value)
    design.save_design()

    design = None
    resistor = None
    gc.collect()
    de.close_workspace()
    digest_after_close = _tree_digest(WORKSPACE)

    de.open_workspace(str(WORKSPACE))
    if not de.cellview_exists(LIBRARY, CELL, VIEW):
        raise RuntimeError("new M4 fixture cellview is missing after same-process reopen")
    reopened = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
    instances = list(reopened.instances)
    exact = [instance for instance in instances if str(instance.inst_name) == INSTANCE]
    if len(exact) != 1:
        raise RuntimeError("new M4 fixture does not contain exactly one R1 after same-process reopen")
    parameters = [parameter for parameter in exact[0].parameters if str(parameter.name) == PARAMETER]
    if len(parameters) != 1:
        raise RuntimeError("new M4 fixture R1 does not contain exactly one R parameter")
    value_after_reopen = str(parameters[0].value)
    if value_after_commit != BASELINE_VALUE or value_after_reopen != BASELINE_VALUE:
        raise RuntimeError("new M4 fixture baseline value failed same-process verification")
    instance_names = [str(instance.inst_name) for instance in instances]

    reopened = None
    exact = []
    parameters = []
    instances = []
    gc.collect()
    de.close_workspace()
    digest_after_reopen = _tree_digest(WORKSPACE)
    if digest_after_reopen != digest_after_close:
        raise RuntimeError("same-process read-only reopen changed the new M4 fixture")

    de.open_workspace(str(original_workspace))
    result = {
        "schema": "ads-bridge-m4-transactional-fixture-create/1",
        "workspace": str(WORKSPACE),
        "future_baseline": str(FUTURE_BASELINE),
        "design": DESIGN_NAME,
        "instance_names": instance_names,
        "parameter": f"{INSTANCE}.{PARAMETER}",
        "value": value_after_reopen,
        "tree_sha256": digest_after_reopen,
        "restored_workspace": str(de.active_workspace().path),
        "thread_id": threading.get_ident(),
        "cold_start_verified": False,
    }
    print("ADS_BRIDGE_M4_FIXTURE_CREATE=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
except BaseException:
    try:
        if de.workspace_is_open() and Path(str(de.active_workspace().path)) != original_workspace:
            de.close_workspace()
        if not de.workspace_is_open():
            de.open_workspace(str(original_workspace))
    except BaseException:
        pass
    if workspace_created:
        print(f"ADS_BRIDGE_M4_PARTIAL_FIXTURE_PRESERVED={WORKSPACE}")
    raise
