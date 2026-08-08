# M0 Addon server spike

This directory is a disposable proof for `PLAN.md` tasks M0-02 and M0-03. It is deliberately
separate from the production package planned for M1.

The module currently proves:

- exact IPv4 loopback binding;
- required 256-bit bearer token;
- bounded, strict UTF-8 JSON/HTTP parsing;
- the four-operation static registry from the M0 protocol;
- idempotent same-configuration start and clean, idempotent stop;
- no Keysight import or network side effect at import time.
- an isolated `_pde_app.ui.execute_in_main_thread()` adapter with a bounded FIFO, result mailbox,
  structured exception boundary, deadline semantics, and exactly one in-flight GUI callback.

The completed M0 runtime connects `health`, `session.inspect`, and
`schematic.inspect_active` to the dispatcher; `capabilities` remains non-dispatched. No hidden test
operation is added to the public RPC whitelist.

## Temporary ADS Python Console load

After the file has been copied to a path readable by the target user, the following can be entered in
the ADS Python Console. This is a future live-test step: do not perform it in the user's current ADS
session without telling the user first.

```python
import sys
sys.path.insert(0, "/absolute/path/to/ads-bridge-lite")

from spikes.m0.ads_bridge_m0_server import (
    generate_token,
    server_status,
    start_server,
    stop_server,
)

token = generate_token()
start_server(port=48765, token=token)
server_status()
```

Keep `token` secret and hand it to the M0 client through the temporary, explicit procedure selected
for the live test. It is intentionally absent from status and logs. Stop with:

```python
stop_server()
```

Starting again with the same host, port, and token is idempotent. Starting with a different
configuration while the listener is alive raises `ServerAlreadyRunningError`.

## M0-03 live dispatcher probe

After transferring this directory to `IC_Server_Local`, import and start the probe from the existing
ADS Python Console:

```python
import sys
sys.path.insert(0, "/absolute/path/containing/spikes")
from spikes.m0.live_dispatcher_probe import start_live_probe
start_live_probe()
```

The Console call creates the dispatcher on the ADS GUI thread and immediately starts a background
caller. Three pure-Python callbacks must return through the GUI thread, followed by one intentional
`ValueError` used to verify structured exception return. It does not import `keysight.ads.de` or read,
modify, save, or close any design.

The result is always printed to the ADS Console on one line prefixed with
`ADS_BRIDGE_M0_LIVE_PROBE_RESULT=`. The probe also attempts to write
`live_dispatcher_probe_result.json` beside itself, but a read-only ic-transfer staging directory is
valid and does not make the dispatcher probe fail. All dispatcher checks must be `true` before M0-03
is marked complete.

## M0-04 loopback client and SSH tunnel

`m0_client.py` contains a strict M0 RPC client and the temporary OpenSSH lifecycle wrapper. Both ends
of the forwarding are fixed to the literal IPv4 loopback address, the SSH target is fixed to
`IC_Server_Local`, and the child is launched without a shell. The implementation rejects `-g`,
non-loopback client hosts, non-registry operations, invalid response identity, oversized responses,
and non-JSON responses.

The bearer token is deliberately unavailable as a command-line option. After an ADS listener has
been started and its token has been handed to the local process out of band, a smoke call has this
shape in PowerShell:

```powershell
$env:ADS_BRIDGE_M0_TOKEN = '<ephemeral token>'
py -3.11 -m spikes.m0.smoke_client capabilities `
  --local-port 48766 `
  --remote-port 48765
Remove-Item Env:ADS_BRIDGE_M0_TOKEN
```

The smoke client starts an equivalent of:

```text
ssh -N -T -o BatchMode=yes -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:48766:127.0.0.1:48765 IC_Server_Local
```

It waits for the local forwarding socket, performs one bounded RPC, prints only the response JSON,
and terminates the owned SSH child. The token environment variable is explicitly removed from the
SSH child's inherited environment.

For the M0-04 transport acceptance test, `live_ssh_tunnel_probe.py` creates a one-request,
M0-shaped endpoint in remote memory. It binds an ephemeral `127.0.0.1` port on `IC_Server_Local`,
writes no remote file, transfers its random token only over encrypted SSH stdin, calls it through a
second loopback-only SSH forwarding with the real `M0Client`, and cleans up both SSH children. It is
not an ADS or dispatcher test; those are M0-03 and M0-05.

## M0-05 ADS health bootstrap

`ads_runtime.py` is the PDE-host adapter. `start_ads_bridge()` must be called from the ADS GUI thread;
it creates the already-tested dispatcher and connects only the fixed `health` handler. The handler
uses the documented `keysight.ads.de.is_pde_app()`, `workspace_is_open()`, and
`active_workspace()` reads. It does not open, modify, save, or close a workspace. ADS Help's
`workspace_elements.md` contains a stale `get_active_workspace()` example, but the ADS 2025 module
index, bundled examples, and the live runtime agree on `active_workspace()`.

For the current M0 runtime, a protected token file is prepared separately with mode `0600`. The ADS
Console bootstrap reads it without echoing its contents:

```python
import sys, types
from pathlib import Path

runtime = "/home/userone/ads-bridge-lite-m0-05-20260807-172511"
package = types.ModuleType("ads_bridge_m0_runtime")
package.__path__ = [runtime]
sys.modules[package.__name__] = package

from ads_bridge_m0_runtime.ads_runtime import start_ads_bridge
token = Path("/home/userone/.ads-bridge-m0-05-token").read_text(encoding="ascii").strip()
start_ads_bridge(port=48765, token=token)
del token
```

The returned status never includes the token. Once started, `live_ads_smoke.py` reads the protected
token internally over encrypted SSH stdio, creates the loopback-only tunnel, calls `capabilities`
and `health`, prints their non-secret structured evidence, and closes its local tunnel. It does not
type into the ADS Console and does not access a design beyond the health operation's active workspace
identity.

## M0-06/M0-07 final live probes

`live_ads_readonly.py` calls the fixed session and schematic reads. The schematic result is sorted,
bounded per section, and contains no reusable ADS object handle. When the Python Console occupies
`current_window()`, the runtime uses the documented `app.find_windows_by_type(1)` read and selects a
target only if exactly one schematic is open; it never switches or opens a window.

`live_ads_resilience.py` verifies authentication failure, target mismatch, invalid payload, bounded
deadline behavior, recovery, and four concurrent callers. The strict `M0Client` intentionally rejects
the M0 spike's incomplete request identity on pre-dispatch validation errors, so the live probe uses a
separate bounded raw-HTTP helper only for those two expected policy errors. This server defect is
recorded for M1 and the production client is not weakened.

The final verified ADS runtime is
`/home/userone/ads-bridge-lite-m0-final-20260808-161722`. Its use remains a manual, disposable M0
bootstrap. The production path and the observed embedded-Python scheduling risk are documented in
[`../../docs/m0-results-and-dispatcher-decision.zh-CN.md`](../../docs/m0-results-and-dispatcher-decision.zh-CN.md).
