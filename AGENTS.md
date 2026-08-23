# Project agent rules

ads-bridge-lite is a thin bridge that lets an Agent use ADS. It is not a
remote-control infrastructure platform.

If a piece of code does not clearly help
`read → modify → simulate → get result`, it should not exist by default.

## Product goal

ads-bridge-lite is a small automation bridge for a single user controlling a
single running ADS GUI, locally or through SSH.

The core product is remote execution inside the running ADS Python runtime:

local Python / AI Agent
→ SSH forwarding
→ running ADS GUI
→ Python execution on the GUI thread
→ `keysight.ads.*`
→ structured result

Local Python should orchestrate high-level work by sending self-contained code
through `AdsSdk.execute_python()`. M4 parameter access and M5 simulation are
proven workflows and optional conveniences, not the center of the product.

Do not wrap each ADS Python API in a new Bridge operation. Prefer local Python
orchestration plus `execute_python()`. Add a typed convenience API only after at
least two real recurring use cases demonstrate clear value. High-level ADS
workflows belong outside the Bridge by default.

Current delivery, checkbox, and stop condition live only in `PLAN.md`.
Do not treat `docs/plan/reference-parity.md`, M4A–M8 specs, or the archived R0
route as the current backlog.

## Simplicity first

- Prefer deleting code over adding abstractions.
- Prefer a direct implementation over a generic framework.
- Reuse existing modules before creating new modules.
- Do not add infrastructure for hypothetical future requirements.
- Do not generalize a feature until at least two real existing use cases need it.

Unless required by a currently observed failure, do NOT introduce:

- hashing/fingerprinting
- CAS systems
- request caches
- persistent state
- reconciliation frameworks
- transaction frameworks
- generic policy engines
- distributed scheduling
- multi-user support
- concurrency frameworks
- new protocol layers
- background daemons
- HTTP services

A mechanism may only be added when it solves a concrete, reproducible problem
in the current ADS workflow.

Do not use robust, production ready, reliable, comprehensive, future proof,
secure, generic, or extensible as task goals. Those words generate complexity.

## Knowledge sources

- For ADS 2025 product knowledge, use the ADS 2025 Help RAG MCP when available.
- For Virtuoso IC25 product knowledge, use the `virtuoso-ic25` MCP when available.
- For implementation reference, inspect
  `D:\Users\Administrator\Documents\GitHub\virtuoso-bridge-lite` read-only and
  only as needed for the current task.
- The reference project is not a parity target or backlog source. Current scope
  and delivery remain controlled by this file and `PLAN.md`.

## Scope control

Before changing code:

1. Read the current delivery section of PLAN.md.
2. Read only the specification directly relevant to the task.
3. Do not recursively study historical documents unless required.

Do not fix unrelated code discovered during the task.

Do not expand the task because an adjacent improvement appears useful.

## Verification cadence

- During development, test only changed files and directly related tests.
- After one feature is complete, run only its relevant tests.
- Run the full quality gate only for release, PR, formal delivery, or when
  explicitly requested.
- After documentation or status updates, do not rerun unrelated full-repo
  Python checks.
- If a scoped check exposes an existing repo-wide issue, report it and keep
  the scope; do not fix unrelated historical files.
- Do not add tests for hypothetical failure modes.
- Do not assert digest formats, fingerprint tampering, or workspace hash tables.

## Deployment authorization

- The user has granted ongoing authorization to deploy this repository's
  bundle and bootstrap files over SSH to
  `IC_Server:/home/userone/.local/share/ads-bridge/` for development and smoke
  validation.
- This standing authorization does not cover another host or remote root, and
  does not authorize remote deletion; those require separate user approval.

## Stop rule

When the requested user-visible workflow works, its relevant test passes, and
no observed regression remains:

STOP.

Do not continue refactoring, hardening, generalizing, documenting, or testing
unrelated areas.
