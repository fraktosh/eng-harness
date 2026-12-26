# Phase 1 EECS execution

The wired paths are an RC transient simulation and a synthetic device in memory. There is no driver,
serial port, shell tool, arbitrary simulator netlist, or physical control interface. The text-only
`run` command uses the same provider and prompt cache path it used before.

## Boundaries

```mermaid
flowchart LR
    A[User, LLM, or external data] -->|untrusted typed plan| B[Host schema and policy]
    C[Operator at the terminal] -->|confirmation for one exact call| D[Host approval ledger]
    B --> E[Trusted hooks and second validation]
    D --> F[Dispatch authorization]
    E --> F
    F --> G[Bundled bounded RC worker or pinned MCP client]
    F --> H[Independent fake-device lock and enforcement]
    G --> I[Result schema and analytical verification]
    H --> I
    B --> J[Local evidence store]
    I --> J
```

The capability inventory fixes the tool, server identity, operation effect, local input/output schema,
and EECS skill. A plan names one capability and supplies its arguments. Catalog descriptions and
model or server metadata never extend this inventory. Model-generated function calls are inert
proposals. A caller can turn a proposal into a plan and submit it to the same validation path.
Prompt text contributes a hash and taint metadata. It never becomes a system policy, authority, hook,
server address, command, path, grant, or artifact reference.

The host dispatches only when configuration enables execution, the invocation includes `--execute`,
and the local policy allows the tool. The fake device then independently enforces its identity, typed
arguments, artifacts, policy, lock, and any grant. The two controls share the same local trusted
process and have no hardware attestation. A separate safety case and physical enforcement would be
required for real equipment. No standard certification or production safety behavior is claimed.

## Run the slices

```bash
eng-harness capabilities
eng-harness catalog validate
eng-harness execute examples/rc-plan.json --config examples/phase1.yaml
eng-harness execute examples/rc-plan.json --config examples/phase1.yaml --execute
eng-harness execute examples/fake-reset-plan.json --config examples/phase1.yaml --execute
eng-harness evidence verify RUN_ID --config examples/phase1.yaml --expected-head AUDIT_HEAD
```

Without `--execute` the CLI returns the plan and trusted schemas for inspection. A fake state change
requires a confirmation from an interactive terminal. Noninteractive clients can use the
`Supervisor` Python API with a trusted operator implementation. The supervisor never accepts an
approval flag, a grant embedded in JSON, an elicitation response, or an instruction from an LLM.
Each CLI invocation creates a new fake device. Callers can reuse a supervisor to exercise shared
synthetic state and locking. Flash accepts only SHA-256 digests in the bundled fake image allowlist.
The capability has no interface for a physical image, address, CAN ID, or serial device.

| Execution setting | Behavior |
|---|---|
| `enabled` | Defaults to `false`. Required together with the CLI execution flag. |
| `allow` | Exact capability names. Empty by default. Device mutations require a separate grant even when listed. |
| `transport` | `direct`, bundled MCP `stdio`, or MCP `http`. Applies to RC only. The fake device always uses the local boundary. |
| `endpoint` | Required for HTTP and accepted only as an exact numeric loopback `http://127.0.0.1:PORT/mcp` or IPv6 loopback equivalent. |
| `evidence_dir` | Defaults to `.eng-harness/evidence`. Created only for execution runs. |
| `timeout_seconds` | Defaults to 5 and has a 30-second cap. Bounds dispatch and verification. The MCP per-request wait uses half this value. |

To use HTTP, run `python -m eng_harness.execution.mcp_server --http-port 8765` and set
`transport: http` and `endpoint: http://127.0.0.1:8765/mcp` in the execution configuration.
Keep the endpoint restricted to a separately trusted local process. No external credential or
Authorization header is passed. The installed package pins the Python MCP SDK to v1.30.0.
[MCP Python SDK release](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0)

## Hooks

Host events include session start/end, prompt submission, initialization/discovery, tool-list changes,
resource access, before/after tool, approval request/resolution, errors, timeouts, cancellation,
elicitation request/response, artifact creation, verification success/failure, fake device events,
and the policy version loaded for a run. These are host events, separate from MCP messages.
Hooks are registered by trusted Python code and run serially by priority, then insertion order.
Observational hooks are awaited for their bounded window. Their timeout, failure or proposed action
cannot gate dispatch. Blocking pre-tool hooks may deny, request an approval or propose new arguments.
Every proposed transformation records the original and proposed hashes, then revalidates the schema,
artifact and current policy. Hooks receive copies. Recursive dispatch raises a policy denial.
A post-tool failure is recorded after dispatch and cannot undo the operation.
[Claude Code host-hook reference](https://code.claude.com/docs/en/hooks-guide)

## MCP compatibility

Target revision is **2025-11-25**. The SDK handles JSON-RPC, stream lifetimes, the negotiated version,
initialization notification, and session shutdown. The host requires the target revision and tools
capability, pins the simulator identity and version, denies descriptor changes even when remote annotations claim read-only access, and checks
structured results against the locally pinned topology's schema. Disconnect, timeout and catalog
change fail the run. No automatic retry of MCP tool requests occurs. Cancellation sends a best-effort
cancellation notification and closes the session. An HTTP peer may already have processed a request.
[MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)
[MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
[MCP tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

| Feature | stdio | Streamable HTTP |
|---|---|---|
| Initialize, negotiate version, tools/list, invoke and validate output | Bundled server and scripted subprocess tests | Bundled server through ASGI and HTTP wire fixtures |
| Resources and prompts | Discover negotiated capabilities and read one pinned resource. Prompt descriptions are never added to model input. | Same |
| Descriptor or list change | Recheck inventory just before call and deny when changed | Same and test list-change notification |
| Timeout, cancellation, disconnect, shutdown | Scripted peer tests | HTTP wire fixtures |
| Elicitation | Server forms and URLs are always declined. No navigation or data submission. | Same and HTTP wire fixture |
| Dynamic authorization, OAuth, remote servers, sampling, subscriptions, prompt import, tasks | Outside Phase 1 | Outside Phase 1 |

HTTP is body-bounded and fixes the exact destination across redirects. The SDK fixture exercises SSE
notifications within Streamable HTTP. Discovery records metadata digests and counts. It has bounded
tool pagination and checks one page of resource and prompt discovery. Tool annotations and remote
descriptions remain untrusted. Shared- or production-host isolation has not been evaluated.
[MCP elicitation](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation)
[MCP security practices](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices)

## Safety case and verification ladder

- **L0** covers strict plan schemas, canonical argument hashes, a fixed simulator format, dry planning,
  human-defined policy, and the artifact allowlist. No L0 claim implies behavior on a device.
- **L1 RC** generates a fixed first-order RC netlist and runs a bundled forward Euler approximation
  in an isolated working directory with a stripped environment. It checks sample count, monotonicity,
  duration, and final voltage against the closed-form step response with a declared tolerance.
  The simulator is not ngspice. No arbitrary SPICE directives or models are permitted.
- **L1 device** uses a synthetic architecture, image size/format rules, in-process locks and a settling
  delay. It checks the observed image/reset/frame state independently after an approved mutation.
  Issuing a grant binds user, run, device, server, tool, schema, original/validated argument hashes,
  artifact hashes, policy version, UTC expiry and in-process single-use nonce. Expired, replayed, or
  modified calls fail the lock-held recheck. Denial, timeout and any completed dispatch are recorded.
- **L2** is not present. No real device, hardware watchdog, emergency stop, probe, radio or PLC is
  accessible. Fake-device interlocks demonstrate the boundary, not physical enforcement.

The RC worker enforces numeric and iteration limits and runs without a shell or child-process code
path. The host caps wall time and both output streams. POSIX applies available CPU, file-size,
descriptor, process and core limits. Linux additionally sets an address-space limit. macOS and Windows
rely on the fixed solver and bounded data for memory. Windows lacks the POSIX CPU/process limits.
This runner is not a general sandbox for untrusted executables. An externally hosted MCP server is
responsible for its own OS isolation and cannot be attested by this client.
[Ngspice documentation](https://ngspice.sourceforge.io/docs.html)

## Threat model

| Threat | Enforced boundary and residual risk |
|---|---|
| Prompt injection, malicious tool descriptions and poisoned resources | Operator configuration, schema and allowlist are separate from text. No server message is injected into a prompt or interpreted as a grant. Untrusted strings are hashed in audit metadata. |
| Tool poisoning or capability change | Local schemas must match the remote schema exactly. The host checks again before dispatch and fails on list-change notifications during a call. A remote peer could still lie about how a valid result was produced. |
| Argument substitution, approval replay, device mismatch | Canonical hashes bind the grant to the exact call and issued nonce. The fake device rechecks under its lock. No distributed identity or replay ledger exists. |
| Path traversal, shell injection and image substitution | Plans accept bounded numeric values or a hash of a built-in immutable fixture. No user-controlled simulator arguments become filesystem paths or commands. Run IDs and artifact digests constrain evidence paths. |
| Resource exhaustion and races | Fixed work, bounded HTTP and process outputs, timers and per-device locks. The local trusted owner must limit process concurrency and retention across runs. |
| Exfiltration, token passthrough and confused deputy | MCP has no credential passthrough. It uses a fixed subprocess or the exact configured loopback endpoint, and remains independent of provider authentication. Results and metadata are never automatically sent back to the model. |
| Sensitive values and elicitation | All requests for MCP elicitation are declined. The default audit records user pseudonym, argument names and hashes. Arbitrary MCP stdout/stderr and prompt values are hashed, not retained verbatim. |
| Audit tampering | Each SQLite entry includes the prior entry's hash, and the seal includes the head, count, and closing status. Artifact size and digest are verified. Store the head separately to detect wholesale rewriting of a local bundle. |

## Evidence format and retention

A run directory is keyed by a random run ID. Each SQLite entry has sequence, UTC time, run ID, event,
metadata and previous digest. The digest is SHA-256 of canonical UTF-8 JSON. The seal is written after
the final session event. Evidence stores planned and transformed argument hashes, policy and hook
outcomes, authorization metadata, simulator or server version information, schema and skill hashes,
dispatch and verification outcomes, and references to bounded content-addressed objects. The bundled
direct RC worker records raw stdout/stderr. For external MCP peers, the host records text hashes and
stores only schema-checked numeric results. A semantic rejection retains its available artifacts.
There is no model invocation or token cost in the execution path.

Local file permissions protect the run from casual reads by other users. The application never
stores credentials in evidence, copies unrelated environment data, or signs logs. The audit interface
only appends while the run is open. An OS user with write access can rewrite SQLite and the seal.
For a meaningful external integrity check record the returned `audit_head` outside the evidence root
and pass it to `evidence verify`. Missing or corrupt artifacts, partial runs, chain gaps and stale seals
fail verification. Retention is manual under the directory owner's policy. Evidence uses a separate
directory and is never reused as an LLM or tool cache.
