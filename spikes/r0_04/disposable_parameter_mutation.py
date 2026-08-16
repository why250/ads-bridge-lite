"""Create, back up, mutate, save, and reread one disposable ADS schematic."""

import gc
import hashlib
import shutil
import threading
from pathlib import Path

from keysight.ads import de
from keysight.ads.de import db_uu

WORKSPACE_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk")
BACKUP_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1-baseline_wrk")
LIBRARY_NAME = "R0Disposable_lib"
DESIGN_NAME = f"{LIBRARY_NAME}:ParameterMutation:schematic"
INSTANCE_NAME = "R1"
PARAMETER_NAME = "R"
INITIAL_VALUE = "1 kOhm"
MUTATED_VALUE = "2 kOhm"


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise RuntimeError("disposable workspace unexpectedly contains a symbolic link")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


if WORKSPACE_PATH.exists() or BACKUP_PATH.exists():
    raise RuntimeError("fixed disposable workspace or baseline path already exists")

original_workspace = str(de.active_workspace().path) if de.workspace_is_open() else None
try:
    WORKSPACE_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if de.workspace_is_open():
        de.close_workspace()

    workspace = de.create_workspace(str(WORKSPACE_PATH))
    workspace.open()
    library_path = WORKSPACE_PATH / LIBRARY_NAME
    de.create_new_library(LIBRARY_NAME, library_path)
    workspace.add_library(LIBRARY_NAME, library_path, de.LibraryMode.NON_SHARED)

    design = db_uu.create_schematic(DESIGN_NAME)
    resistor = design.add_instance(("ads_rflib", "R", "symbol"), (0.0, 0.0), name=INSTANCE_NAME)
    resistor.parameters[PARAMETER_NAME].value = INITIAL_VALUE
    design.save_design()
    created_value = str(resistor.parameters[PARAMETER_NAME].value)

    design = None
    resistor = None
    gc.collect()
    de.close_workspace()
    baseline_source_sha256 = tree_digest(WORKSPACE_PATH)
    shutil.copytree(WORKSPACE_PATH, BACKUP_PATH)
    baseline_copy_sha256 = tree_digest(BACKUP_PATH)
    if baseline_source_sha256 != baseline_copy_sha256:
        raise RuntimeError("disposable workspace baseline copy does not match its source")

    workspace = de.open_workspace(str(WORKSPACE_PATH))
    design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.WRITE)
    resistor = design.instances[INSTANCE_NAME]
    value_before = str(resistor.parameters[PARAMETER_NAME].value)
    with db_uu.Transaction(design, "R0 disposable parameter mutation") as transaction:
        resistor.parameters[PARAMETER_NAME].value = MUTATED_VALUE
        transaction.commit()
    value_after_set = str(resistor.parameters[PARAMETER_NAME].value)
    design.save_design()

    design = None
    resistor = None
    gc.collect()
    de.close_workspace()
    workspace = de.open_workspace(str(WORKSPACE_PATH))
    reread_design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
    value_after_reopen = str(reread_design.instances[INSTANCE_NAME].parameters[PARAMETER_NAME].value)
    reread_design = None
    gc.collect()
    de.close_workspace()

    mutated_workspace_sha256 = tree_digest(WORKSPACE_PATH)
    backup_after_mutation_sha256 = tree_digest(BACKUP_PATH)
    if backup_after_mutation_sha256 != baseline_copy_sha256:
        raise RuntimeError("baseline copy changed during disposable mutation")
    if mutated_workspace_sha256 == baseline_copy_sha256:
        raise RuntimeError("saved disposable workspace did not diverge from its baseline")

    if original_workspace is not None:
        de.open_workspace(original_workspace)

    bridge_result = {
        "original_workspace": original_workspace,
        "restored_workspace": str(de.active_workspace().path) if de.workspace_is_open() else None,
        "disposable_workspace": str(WORKSPACE_PATH),
        "baseline_workspace": str(BACKUP_PATH),
        "design": DESIGN_NAME,
        "instance": INSTANCE_NAME,
        "parameter": PARAMETER_NAME,
        "created_value": created_value,
        "value_before": value_before,
        "value_after_set": value_after_set,
        "value_after_reopen": value_after_reopen,
        "baseline_source_sha256": baseline_source_sha256,
        "baseline_copy_sha256": baseline_copy_sha256,
        "mutated_workspace_sha256": mutated_workspace_sha256,
        "backup_after_mutation_sha256": backup_after_mutation_sha256,
        "script_thread_id": threading.get_ident(),
    }
except BaseException:
    if original_workspace is not None:
        try:
            if de.workspace_is_open() and str(de.active_workspace().path) != original_workspace:
                de.close_workspace()
            if not de.workspace_is_open():
                de.open_workspace(original_workspace)
        except BaseException:
            pass
    raise
