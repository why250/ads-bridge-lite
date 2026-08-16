"""Read the current ADS workspace through the R0 Python script bridge."""

import threading

from keysight.ads import de

workspace_open = de.workspace_is_open()
bridge_result = {
    "is_pde_app": de.is_pde_app(),
    "workspace_open": workspace_open,
    "workspace_path": str(de.active_workspace().path) if workspace_open else None,
    "script_thread_id": threading.get_ident(),
}
