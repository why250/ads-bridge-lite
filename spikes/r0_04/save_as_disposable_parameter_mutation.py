"""Mutate a read-only baseline and save it as a new disposable cellview."""

import gc
import hashlib
import threading
from pathlib import Path
from typing import Any

from keysight.ads import de
from keysight.ads.de import db_uu

WORKSPACE_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk")
BACKUP_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1-baseline_wrk")
BASELINE_DESIGN = "R0Disposable_lib:ParameterMutation:schematic"
RESULT_DESIGN = "R0Disposable_lib:ParameterMutationResult:schematic"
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


def exact_parameter_value(design: Any, instance_name: str, parameter_name: str) -> tuple[Any, Any, str]:
    instances = [instance for instance in design.instances if str(instance.inst_name) == instance_name]
    if len(instances) != 1:
        raise RuntimeError("design does not contain exactly one requested instance")
    parameters = [parameter for parameter in instances[0].parameters if str(parameter.name) == parameter_name]
    if len(parameters) != 1:
        raise RuntimeError("instance does not contain exactly one requested parameter")
    return instances[0], parameters[0], str(parameters[0].value)


original_workspace = str(de.active_workspace().path) if de.workspace_is_open() else None
try:
    target_before_sha256 = tree_digest(WORKSPACE_PATH)
    backup_before_sha256 = tree_digest(BACKUP_PATH)
    if target_before_sha256 != EXPECTED_BASELINE_SHA256 or backup_before_sha256 != EXPECTED_BASELINE_SHA256:
        raise RuntimeError("disposable target or backup no longer matches the verified baseline")

    if de.workspace_is_open():
        de.close_workspace()
    de.open_workspace(str(WORKSPACE_PATH))
    if de.cellview_exists("R0Disposable_lib", "ParameterMutationResult", "schematic"):
        raise RuntimeError("fixed disposable result cellview already exists")
    baseline = db_uu.open_design(BASELINE_DESIGN, de.db.DesignMode.READ_ONLY)
    resistor, parameter, value_before = exact_parameter_value(baseline, INSTANCE_NAME, PARAMETER_NAME)
    if value_before != INITIAL_VALUE:
        raise RuntimeError("baseline R1.R no longer has the verified initial value")
    parameter.value = MUTATED_VALUE
    value_after_set = str(parameter.value)
    if value_after_set != MUTATED_VALUE:
        raise RuntimeError("in-memory disposable R1.R did not accept the requested value")
    baseline.save_design_as(RESULT_DESIGN)

    baseline = None
    resistor = None
    parameter = None
    gc.collect()
    de.close_workspace()
    de.open_workspace(str(WORKSPACE_PATH))
    result_design = db_uu.open_design(RESULT_DESIGN, de.db.DesignMode.READ_ONLY)
    _, _, value_after_reopen = exact_parameter_value(result_design, INSTANCE_NAME, PARAMETER_NAME)
    if value_after_reopen != MUTATED_VALUE:
        raise RuntimeError("saved-as disposable R1.R did not reread as the requested value")
    baseline_check = db_uu.open_design(BASELINE_DESIGN, de.db.DesignMode.READ_ONLY)
    _, _, baseline_value_after = exact_parameter_value(baseline_check, INSTANCE_NAME, PARAMETER_NAME)
    if baseline_value_after != INITIAL_VALUE:
        raise RuntimeError("baseline cellview changed during save-as mutation")

    result_design = None
    baseline_check = None
    gc.collect()
    de.close_workspace()
    mutated_workspace_sha256 = tree_digest(WORKSPACE_PATH)
    backup_after_sha256 = tree_digest(BACKUP_PATH)
    if backup_after_sha256 != EXPECTED_BASELINE_SHA256:
        raise RuntimeError("baseline copy changed during save-as mutation")
    if mutated_workspace_sha256 == EXPECTED_BASELINE_SHA256:
        raise RuntimeError("saved-as disposable workspace did not diverge from its baseline")

    if original_workspace is not None:
        de.open_workspace(original_workspace)
    bridge_result = {
        "original_workspace": original_workspace,
        "restored_workspace": str(de.active_workspace().path) if de.workspace_is_open() else None,
        "disposable_workspace": str(WORKSPACE_PATH),
        "baseline_workspace": str(BACKUP_PATH),
        "baseline_design": BASELINE_DESIGN,
        "result_design": RESULT_DESIGN,
        "instance": INSTANCE_NAME,
        "parameter": PARAMETER_NAME,
        "value_before": value_before,
        "value_after_set": value_after_set,
        "value_after_reopen": value_after_reopen,
        "baseline_value_after": baseline_value_after,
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
