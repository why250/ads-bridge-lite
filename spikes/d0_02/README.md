# D0 Python raw bridge live smoke

This directory contains the D0-02 read-only live smoke. The smoke never modifies or saves an ADS design, but the
opt-in endpoint exposes arbitrary Python execution and is therefore development-only.

The intended sequence is:

1. Deploy one immutable release containing the D0 implementation.
2. Verify that the current default manual endpoint, if any, has not silently gained `script.execute`.
3. In one fully started ADS 2025 process, the user explicitly runs the fixed `manual_attach_raw_demo()` bootstrap once.
4. Establish the existing SSH loopback forwarding to the owner-only remote Unix socket.
5. Run `live_raw_python_probe.py` locally. It imports `keysight.ads.de` inside ADS, reads PDE/workspace state, returns the
   value through `bridge_result`, and proves its thread ID matches the dispatcher GUI-thread metadata.
6. Allow the endpoint to stop with ADS, or explicitly stop the owned endpoint after evidence is captured.

`live_raw_python_probe.py` does not start ADS, control the Interactive Python Console, create a tunnel, retry a timed-out
request, modify a workspace, or persist response logs. The exact immutable release path and user bootstrap command must
be recorded with the live evidence before execution.
