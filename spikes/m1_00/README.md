# M1-00 Qt event-loop IPC spike

This directory is a disposable proof for `PLAN.md` task M1-00. It validates the production direction
without creating the M1 package planned by M1-01.

The endpoint uses `PySide2.QtNetwork.QLocalServer` inside the ADS GUI process. Every accepted request
is emitted through a `Qt.QueuedConnection` to a fixed GUI-thread slot. A separate process uses a
standard-library Unix-domain socket client; no HTTP listener, SSH process, or blocking network loop
runs in ADS embedded Python.

## Safety boundary

- The socket parent must be owned by the ADS user and grant no group/other access.
- The socket is forced to mode `0600`; an existing or stale path is never replaced automatically.
- The registry contains only `probe`, `probe.raise`, and bounded `probe.sleep` operations.
- Frames, deadlines, sleep duration, response size, and exception text are bounded.
- A handler that finishes after its deadline returns `completion_unknown`; it is never claimed to
  have been cancelled.
- PySide2, `QCoreApplication`, or GUI-thread identity failure marks the capability unavailable. There
  is no raw Python/AEL or private `_pde_app` fallback.
- The fixed probe reads only PDE/workspace/window identity and never opens, saves, or modifies a
  design.

## Local unit tests

```powershell
python -W error -m unittest discover -s tests/m1_00 -v
```

## Live workflow

Deploy the repository-relative `spikes/m1_00` package under a private remote runtime root. Create a
separate mode-`0700` socket directory, add the runtime root to `sys.path` in the ADS Python Console,
and call:

```python
from spikes.m1_00.capability import start_qt_endpoint
start_qt_endpoint("/absolute/private/directory/endpoint.sock")
```

From an external process on the ADS host:

```bash
PYTHONPATH=/runtime/root python3 -m spikes.m1_00.live_probe suite \
  --socket-path /absolute/private/directory/endpoint.sock
```

Stop from the ADS Python Console:

```python
from spikes.m1_00.qt_endpoint import stop_endpoint
stop_endpoint()
```

The live acceptance sequence also records manual main-window/schematic switching, clean stop/restart,
an unavailable endpoint after ADS exit, and before/after workspace file digests.

