# M3-07 ADS 2025 live fixture probe

These two scripts are versioned acceptance artifacts for M3-07. They do not open, switch, update, save, or modify an
ADS design.

- `bootstrap.py` must be executed once in the ADS 2025 Interactive Python Console. It disables bytecode writes before
  importing the immutable deployment release, binds the ADS 2025 window/design adapter, and starts only the fixed health
  and M3 read handlers on a new owner-only Unix socket.
- `live_probe.py` runs outside ADS with the bundled Python. It repeats session, catalog, and explicit schematic reads,
  checks a missing explicit target fails closed with candidates, verifies seven workspace file hashes are unchanged, and
  writes one new mode-0600 canonical fixture candidate beside the probe.

The runtime and output paths are unique to the recorded 2026-08-09 M3-07 acceptance. Do not reuse them as a general
installation mechanism; immutable package deployment remains the responsibility of `DeploymentManager`.
