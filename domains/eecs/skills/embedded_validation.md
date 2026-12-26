1. Identify target revision, firmware artifact and build, fixture, interface, and expected measurements. Start with build checks, emulation, or recorded telemetry.
2. For a live bench plan, specify read/write scope, device allowlist, safe limits, locks, and timeouts. Bind any state-changing approval to the exact device, artifact, and operation. Missing limits or authorization block the action.
3. Plan independent post-action checks against expected version, telemetry, and acceptance limits. Define stop conditions, recovery, and evidence redaction.
4. Record results by device, test case, and run.
