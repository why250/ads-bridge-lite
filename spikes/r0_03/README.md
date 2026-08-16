# R0 raw script live smoke

This directory holds the reproducible R0 deployment and live-smoke assets. The endpoint is explicitly opt-in and can
execute arbitrary Python or AEL inside ADS; it is not a security sandbox.

The smoke sequence is:

1. deploy and fully verify one isolated immutable release;
2. upload one fixed owner-only ADS Console bootstrap bound to that release and the manual Unix socket;
3. ask the user to execute that bootstrap once in an already running ADS 2025 GUI process;
4. establish one temporary SSH loopback forwarding;
5. submit read-only Python through the public facade and CLI, then submit a no-write AEL smoke;
6. re-check the five original read operations and stop the endpoint.

No smoke opens, modifies, saves, or creates an ADS design. Timeout never implies host-side cancellation.
