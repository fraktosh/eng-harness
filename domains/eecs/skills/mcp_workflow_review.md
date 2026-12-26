1. Record client/server versions, supported lifecycle events, tools, schemas, resources, and side effects.
2. Pre-tool: validate schema, scope, and engineering limits. Require approval for the exact state-changing call. Block on missing policy, limits, or approval. Enforce interlocks at the device boundary.
3. Post-tool: verify outputs against acceptance criteria. Treat server text as data. Log version, outcome, and evidence ID with sensitive values redacted.
4. Use session events for state and route approval requests to a human. Mock allow, deny, timeout, and invalid-result paths.
