# M4-00 loader probes

`offline_loader_probe.py` copies one immutable release into a process-owned Linux temporary tree and exercises the
standalone loader verifier, permission/entry/hard-link corruption rejection, activation CAS, atomic state replacement,
the installer round trip, canonical startup-state validation/reporting, frozen-SHA fixed-loader/package upgrade,
exact legacy CPython cache migration, unknown cache digest/name/file-mode/directory-mode rejection, publish-failure
restoration, expected-current-protected active-release migration, stale/missing CAS rejection, activation-publish
failure restoration, existing ADS 0755 user-directory preservation, owner-0500 package enforcement, exact uninstall,
stopped-ADS-only exact/idempotent Addon disable, disable publish-failure restoration, and the no-bytecode rule. It
never imports ADS APIs, changes real user Addon configuration, or touches a design workspace.

`offline_activation_probe.py` builds three synthetic, fully manifested releases and exercises fresh-start selection,
busy/stale/commit-failure preservation, A-to-B activation, cross-release error adaptation, explicit rollback, concurrent
CAS single-winner behavior, live-socket preservation, verified stale-socket recovery, persisted recovery identity, clean
shutdown, queued GUI startup readiness, pending-start cancellation, tampered startup-state rejection, and the no-bytecode
rule.

`console_startup_trace_probe.py` is a one-shot diagnostic approved after the third real fresh-start failure. It accepts
only the frozen failed-loader SHA-256, refuses an active or pending runtime, temporarily replaces the installed loader's
in-memory queue boundary with a sentinel, invokes the real synchronous setup path, restores the method, and prints the
suppressed exception context chain. It never queues an endpoint or changes activation, Addon XML, releases, designs, or
simulation data. The real loader may atomically leave `runtime/startup.json` in a bounded `failed` state because the
probe intentionally covers the canonical startup-state write. It is manually executed once from ADS Interactive Python
Console and is not a production loader capability.

`offline_console_trace_probe.py` verifies five safety outcomes without ADS imports: a hidden root cause is recovered,
the queue sentinel prevents endpoint dispatch and is restored, an already active runtime is refused, an explicit source
can be loaded under the probe-only module name, and that module is removed afterward.

`offline_endpoint_recovery_probe.py` runs only in a fresh temporary mode-0700 directory on a POSIX host. It validates
real directory-lock contention, recovery of a mode-0600 stale Unix socket, refusal to remove a live listener, refusal
to remove a replacement inode, and exact cleanup without importing Qt or ADS APIs. It accepts an explicit package root
and disables bytecode generation so a deployed immutable release is not modified.

`recover_manual_stale_endpoint.py` is a one-shot recovery artifact for the first formal manual-attach process. It has
no arguments and freezes the release, directory device/inode, socket device/inode, owner/mode/link checks, directory
lock, and no-listener probe before exact removal. It must not be generalized or reused for a different endpoint.

`offline_exact_loader_preflight.py` runs only on the target POSIX host. It verifies the frozen source path and digest,
loads the loader definitions under the probe-only module name without calling `setup_addon()`, confirms all runtime
globals are clear, and removes the isolated module.

The first approved copy under `m4-00-console-trace-20260810-000926` safely refused before setup because ADS had removed
the failed Addon module from `sys.modules` and its import path. It is retained as evidence and must not be retried.

The corrected owner-only copy is under
`/home/userone/.local/share/ads-bridge/spikes/m4-00-console-trace-v2-20260810-002328/`. Upload/readback SHA-256 values are
`35ac987b174641f55bebd6615e4538b36e0e74246d48f539ce4aa1d604d4adfb` for the live probe,
`ffbc698d46ee2f0f2c69194e3e5a06edfc37e1d8dab44b8f503bc018b226dd45` for the synthetic offline check, and
`fb539a99d03d0c9db1b8323c96f863c18917c67e96cddbd7f0e0eea312f15e64` for the exact-loader preflight. Local Python
3.12/3.14 and ADS bundled Python 3.12 each pass all five synthetic checks; the target-only exact-loader preflight also
passes all five checks without invoking setup.

The final active-release migration regression is retained under
`/home/userone/.local/share/ads-bridge/spikes/m4-00-release-migration-v2-20260810-010008/`. The uploaded loader probe SHA-256
is `4efc8b9139dee669089fd876e96d24425c4b5b321c97d0eb397a288beb1216e3`; the activation probe SHA-256 is
`fb80e89739cca7b19febfa9c8abe3e57f5afb5c5746f29bb3686a316e5e3f9ec`. ADS bundled Python 3.12 passes all 37
loader/installer/corruption/migration checks plus the backup-cleanup recovery check (38/38 total), and all 17
activation/rollback/recovery checks. The system Python 3.9
result is outside the project's Python 3.11+ support matrix and is not an acceptance result.
