"""Read the partial R0-04 disposable workspace without changing its designs."""

import gc
import hashlib
import threading
from pathlib import Path

from keysight.ads import de
from keysight.ads.de import db_uu

WORKSPACE_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk")
BACKUP_PATH = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1-baseline_wrk")
DESIGN_NAME = "R0Disposable_lib:ParameterMutation:schematic"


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
    target_sha256 = tree_digest(WORKSPACE_PATH)
    backup_sha256 = tree_digest(BACKUP_PATH)
    if de.workspace_is_open():
        de.close_workspace()
    de.open_workspace(str(WORKSPACE_PATH))
    design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
    instances = []
    for instance in design.instances:
        parameters = [{"name": str(parameter.name), "value": str(parameter.value)} for parameter in instance.parameters]
        instances.append(
            {
                "inst_name": str(instance.inst_name),
                "master": str(instance.master_lcv_name.design_name),
                "parameters": parameters,
            }
        )
    design = None
    gc.collect()
    de.close_workspace()
    if original_workspace is not None:
        de.open_workspace(original_workspace)
    bridge_result = {
        "original_workspace": original_workspace,
        "restored_workspace": str(de.active_workspace().path) if de.workspace_is_open() else None,
        "target_sha256": target_sha256,
        "backup_sha256": backup_sha256,
        "target_matches_backup": target_sha256 == backup_sha256,
        "instances": instances,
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
