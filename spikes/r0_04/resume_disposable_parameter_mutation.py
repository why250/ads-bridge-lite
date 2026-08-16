"""Resume the verified R0-04 baseline and mutate its one exact resistor."""

import gc
import hashlib
import threading
from pathlib import Path

from keysight.ads import de
from keysight.ads.de import db_uu

WORKSPACE_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk")
BACKUP_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1-baseline_wrk")
DESIGN_NAME = "R0Disposable_lib:ParameterMutation:schematic"
INSTANCE_NAME = "R1"
PARAMETER_NAME = "R"
INITIAL_VALUE = "1 kOhm"
MUTATED_VALUE = "2 kOhm"
EXPECTED_BASELINE_SHA256 = "d060520e4e4d6ad733d6ac24f2863becc6d5604a5c8f726901fa540f562e44de"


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


original_workspace = str(de.active_workspace().path) if de.workspace_is_open() else None
try:
    target_before_sha256 = tree_digest(WORKSPACE_PATH)
    backup_before_sha256 = tree_digest(BACKUP_PATH)
    if target_before_sha256 != EXPECTED_BASELINE_SHA256 or backup_before_sha256 != EXPECTED_BASELINE_SHA256:
        raise RuntimeError("disposable target or backup no longer matches the verified baseline")

    if de.workspace_is_open():
        de.close_workspace()
    de.open_workspace(str(WORKSPACE_PATH))
    design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.WRITE)
    resistor = db_uu.find_instance(design, INSTANCE_NAME)
    if resistor is None or str(resistor.inst_name) != INSTANCE_NAME:
        raise RuntimeError("disposable design does not resolve the exact R1 instance")
    parameter = resistor.parameters[PARAMETER_NAME]
    if str(parameter.name) != PARAMETER_NAME:
        raise RuntimeError("disposable R1 does not resolve the exact R parameter")
    value_before = str(parameter.value)
    if value_before != INITIAL_VALUE:
        raise RuntimeError("disposable R1.R no longer has the verified baseline value")

    with db_uu.Transaction(design, "R0 disposable parameter mutation") as transaction:
        parameter.value = MUTATED_VALUE
        transaction.commit()
    value_after_set = str(parameter.value)
    design.save_design()

    design = None
    resistor = None
    parameter = None
    gc.collect()
    de.close_workspace()
    de.open_workspace(str(WORKSPACE_PATH))
    reread_design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
    reread_resistor = db_uu.find_instance(reread_design, INSTANCE_NAME)
    if reread_resistor is None or str(reread_resistor.inst_name) != INSTANCE_NAME:
        raise RuntimeError("saved disposable design no longer resolves the exact R1 instance")
    reread_parameter = reread_resistor.parameters[PARAMETER_NAME]
    if str(reread_parameter.name) != PARAMETER_NAME:
        raise RuntimeError("saved disposable R1 no longer resolves the exact R parameter")
    value_after_reopen = str(reread_parameter.value)
    if value_after_set != MUTATED_VALUE or value_after_reopen != MUTATED_VALUE:
        raise RuntimeError("saved disposable R1.R did not reread as the requested value")

    reread_design = None
    gc.collect()
    de.close_workspace()
    mutated_workspace_sha256 = tree_digest(WORKSPACE_PATH)
    backup_after_sha256 = tree_digest(BACKUP_PATH)
    if backup_after_sha256 != EXPECTED_BASELINE_SHA256:
        raise RuntimeError("baseline copy changed during resumed mutation")
    if mutated_workspace_sha256 == EXPECTED_BASELINE_SHA256:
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
        "value_before": value_before,
        "value_after_set": value_after_set,
        "value_after_reopen": value_after_reopen,
        "baseline_sha256": EXPECTED_BASELINE_SHA256,
        "mutated_workspace_sha256": mutated_workspace_sha256,
        "backup_after_sha256": backup_after_sha256,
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
