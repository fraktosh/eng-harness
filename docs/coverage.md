# EECS catalog coverage

Catalog 1.1.0 targets MCP 2025-11-25.

Sources describe external components. Test references are local Phase 1 evidence.

Partial implementations and unverified claim details are described per row.

- implemented · 22
- rejected · 3
- simulated-only · 21
- unsupported · 4
- unverified · 43
- wrapper-available · 7

| ID | Entry | Status | Disposition |
|---|---|---|---|
| 1 | SPICE Circuit Simulation | implemented | Runs validated decks on a local ngspice and checks four circuit families against closed-form results. LTspice is not supported, and MCP exposes only the bounded RC simulator. [ngspice](https://ngspice.sourceforge.io/docs.html) [mcp-sdk](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) |
| 2 | Power Flow Analysis | wrapper-available | PowerMCP documents OpenDSS. Feeder and hosting-capacity scope were not reproduced. [powermcp](https://github.com/Power-Agent/PowerMCP) [opendss](https://opendss.epri.com/opendss_documentation.html) |
| 3 | PowerFactory Automation | unverified | Vendor scripting exists. The exact wrapper, tool count and study coverage need a pinned source. [powerfactory](https://www.digsilent.org/en/scripting-and-automation.html) |
| 4 | PyPSA Energy Modeling | wrapper-available | Publisher documents the wrapper. No model or solver run was reproduced. [pypsa](https://github.com/open-energy-transition/pypsa-mcp) |
| 5 | PLECS Simulation | unverified | Identify and pin the exact wrapper and confirm RPC parity and licensed simulator access. |
| 6 | PSCAD Live Control | unverified | A PSCAD module is visible. Live edit scope and supported versions were not verified. [powermcp](https://github.com/Power-Agent/PowerMCP) |
| 7 | Power Electronics Design | unverified | Identify the canonical repository and reconcile the exact advertised tool set. |
| 8 | RTL-to-GDSII Flow | unverified | OpenLane documents the ASIC flow. Verify the named MCP wrappers and their supported flow. [openlane](https://github.com/AUCOHL/OpenLane/blob/main/Readme.md) |
| 9 | Verilog and SystemVerilog lint and simulation | unverified | A separate EDA wrapper is published. Exact mcp-verilog identity and toolchain need pinning. [silica](https://pypi.org/project/silica-eda/) |
| 10 | FPGA Synthesis and Implementation | unverified | Confirm the named server, Vivado versions, device licensing and bitstream limits. |
| 11 | Formal Verification | wrapper-available | Publisher documents EDA/formal support. Exact backend coverage and trace semantics need reproduction. [silica](https://pypi.org/project/silica-eda/) |
| 12 | PCB Design Automation | unverified | Official KiCad CLI supports outputs and checks. Full claimed MCP editing and BOM scope are unconfirmed. [kicad](https://docs.kicad.org/10.0/en/cli/cli.pdf) |
| 13 | Altium Designer Bridge | unverified | Pin a wrapper and verify supported Altium releases and licensing. |
| 14 | Signal Integrity and EMC | unverified | The solver is documented. The claimed MCP wrapper and acceptance scope were not verified. [openems](https://docs.openems.de/en/latest/concepts/simulation.html) |
| 15 | RF and Microwave Engineering | unverified | Establish the wrapper and verify supported ports, data formats and operations. |
| 16 | GNU Radio SDR Flowgraphs | unverified | Verify wrapper identity, tool count and limits on hardware or transmissions. |
| 17 | FAUST DSP Compilation | unverified | Pin the server and separate static inspection from audio execution. |
| 18 | Control System Design | unverified | Identify supported products, licenses and wrapper API. |
| 19 | Model Predictive Control | unverified | Find a primary wrapper source and verify which operations are exposed. |
| 20 | System Identification | unverified | Find a pinned MCP wrapper with a reproducible identification example. |
| 21 | Battery Modeling | unverified | PyBaMM documents battery simulation. The MCP wrapper and cycle scope need verification. [pybamm](https://docs.pybamm.org/en/stable/index.html) |
| 22 | Renewable Energy Modeling | unverified | Find the exact wrappers and verify input data and dependency requirements. |
| 23 | PVsyst Headless Workflows | unverified | PVsyst documents a simulation CLI. Verify the wrapper and each additional feature. [pvsyst](https://www.pvsyst.com/help-cli/reference/index.html) |
| 24 | Embedded Firmware Development | simulated-only | Fake architecture fixture and checks only. No compiler, firmware, SDK or hardware integration. |
| 25 | Firmware Flashing and Debugging | simulated-only | Fake flash operation only. Named server and debug probe behavior remain unverified. |
| 26 | Serial and UART Instrument Control | simulated-only | Fake read-only state serves as test telemetry. No serial or NodeMCU connection or wrapper verification. |
| 27 | GPIB and VISA Instrument Control | simulated-only | Fake instrument-style read and lock coverage. No VISA, GPIB, DAQ or claimed wrapper test. |
| 28 | Hardware-in-the-Loop Automation | simulated-only | Host plus fake device exercise approved mutations. Exact server and six-server count unverified. |
| 29 | Industrial IoT and SCADA | wrapper-available | AWS documents SiteWise modeling, which does not establish live PLC control or Ignition support. [sitewise](https://aws.amazon.com/about-aws/whats-new/2025/09/aws-sitewise-mcp-server-modeling/) |
| 30 | Drone Command and Control | rejected | Live actuators and drone control are out of baseline scope. No wrapper validation or dispatch route. |
| 31 | Quantum Circuit Execution | wrapper-available | Original project documents circuit and runtime servers. Backend-specific Heron execution not reproduced. [qiskit](https://github.com/Qiskit/mcp-servers) |
| 32 | Quantum-HPC Hybrid Workflows | unverified | Pin the exact wrapper, backend access and supported emulator configurations. |
| 33 | Neuromorphic and ML Accelerators | unverified | Locate original skill files and reproduce inputs or reference metrics. |
| 34 | PCB Stack-Up Design | unverified | Unique skill ID is not sufficient to identify a canonical source. |
| 35 | EMC and Standards Compliance | unverified | Confirm identity and licensed availability. A reference alone is not compliance evidence. |
| 36 | Component Database Lookup | unverified | Confirm the data provider, license, provenance and exact server. |
| 37 | Test Equipment Automation | unverified | Pin the skill implementation and validate against documented or simulated instrument commands. |
| 38 | Datasheet Digitisation | unverified | Identify the server and verify extraction accuracy and source rights. |
| 39 | Thermal Analysis | unverified | Find the exact solver wrapper and supported thermal workflows. |
| 40 | Grid Static Analysis | unverified | Verify the original agent and semantic validator. Baseline has no script execution route. |
| 41 | Internally Enforced Safety Constraints | simulated-only | Fake broker independently enforces identity, policy, image limits and approval. No drive controller. |
| 42 | Hardware-Safety-Gated Execution | simulated-only | Exact-call grants are consumed only at a fake device or simulation boundary. No quantum hardware integration. |
| 43 | Deny-by-Default State Changes | simulated-only | All four fake operations require exact approval independent of the plan. |
| 44 | Trust Gate Middleware | unsupported | Phase 1 uses deterministic taint and allowlists. No scored autonomy. |
| 45 | Real-Time Safety Interlocks | rejected | Physical vehicle control is outside baseline. Exact third-party claim unverified. |
| 46 | Hardware-Attested Policy Enforcement | unverified | No verified pinned TEE implementation. Local audit uses unsigned hashes. |
| 47 | Device-Rule Matching | simulated-only | Stable fake identity is enforced. Physical USB enumeration and attestation are absent. |
| 48 | Pre-Tool Policy Hooks | implemented | Host policy fails closed, including recheck at fake device boundary. |
| 49 | Confirmation Prompts for Dangerous Commands | unverified | No Victron integration. Locate its versioned confirmation logic and reproduce before claiming coverage. |
| 50 | Schema Validation | implemented | Trusted input schemas and pinned MCP output schemas are verified independently of annotations. [mcp-tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) [mcp-sdk](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) |
| 51 | Post-Simulation Verification Gate | simulated-only | RC semantic gate is implemented. No PVsyst result or exact claimed gate was reproduced. [pvsyst](https://www.pvsyst.com/help-cli/reference/index.html) |
| 52 | Static Pre-Checks and Semantic Validation | simulated-only | Analogous RC input checks and semantic gate only. No grid runner or dynamic feedback loop. |
| 53 | Command Timeouts and Locks | simulated-only | Per-fake-device lock and bounded invocation. No physical probe lock. |
| 54 | Read-Only and Read-Write Modes | simulated-only | Fake state query may be allowlisted separately from approval-gated simulated mutations. |
| 55 | Autonomy Policy Levels | unsupported | No trust-score bands or learned privilege. |
| 56 | Hardware Attestation and Secure Boot | unsupported | No device attestation, MDM or secure boot integration. |
| 57 | Audit Trail and Signed Receipts | implemented | Names and hashes recorded with an unsigned hash-chain seal. Signed receipt claim remains unverified. |
| 58 | Blocking and Non-Blocking Hook Modes | implemented | Blocking pre-hooks gate dispatch. Observational hooks cannot influence authorization. |
| 59 | Resource-Scoped Rules | implemented | Phase 1 scopes tools, fixed server, fake device and images. Arbitrary path or subsystem policy is unsupported. |
| 60 | Inversion of Control | implemented | Explicit typed plan and deterministic dispatch. Prompt text confers no privilege and cannot auto-dispatch. |
| 61 | Explicit Artifact Lists | simulated-only | Fake flash accepts an exact built-in image digest only. |
| 62 | Flash-Before-Read Delay | simulated-only | Enforced configurable synthetic delay. No three-second or serial reliability claim. |
| 63 | Architecture-Aware Size Checks | simulated-only | Fake image marker and architecture capacity validated under lock. |
| 64 | MCP Gateway Policy Engine | implemented | Embedded host checks allow and deny. Generic external gateway and arbitrary redact policies are absent. [mcp-security](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices) |
| 65 | Client-Side Pre-Tool Chain | implemented | Trusted hooks run in order and transformations are revalidated. |
| 66 | Elicitation Protocol Hooks | implemented | Requests are audited and declined. No automatic approval or secret entry. [mcp-elicitation](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation) [mcp-sdk](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) |
| 67 | Session-Level Hook Interception | implemented | Implemented as local host events. No dependency on Claude Code hooks. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) |
| 68 | Tool-Use Reporting | implemented | Local evidence captures outcomes and decisions. No external telemetry. |
| 69 | Taint Tracking for MCP | implemented | Host tags and isolates untrusted inputs and results. Exact mcp-cage database claim is unverified. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) [mcp-security](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices) |
| 70 | World-Model Validation | unverified | No file edit or world-model integration. Find pinned source and constraints. |
| 71 | PreToolUse Hook | implemented | Host hook gates and transforms under revalidation. Approval authority remains outside the hook. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) |
| 72 | PostToolUse Hook | implemented | Host event and evidence are separate from MCP protocol. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) |
| 73 | Session Hook | implemented | Explicit lifecycle events on each execution bundle. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) |
| 74 | Elicitation Hook | implemented | Local events record request and refusal without arguments or form values. [mcp-elicitation](https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation) [claude-hooks](https://code.claude.com/docs/en/hooks-guide) [mcp-sdk](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) |
| 75 | UserPromptSubmit Hook | implemented | Execution records a prompt digest and taint. Prompt-only model calls stay isolated. [claude-hooks](https://code.claude.com/docs/en/hooks-guide) |
| 76 | Tool Guard Hook | implemented | Host-owned equivalents are implemented. Named external bundle unverified. |
| 77 | Command Execute Before Hook | unsupported | No arbitrary shell or command-execution interface. |
| 78 | Tool Execute After Hook | implemented | Host action produces outcome and artifact events without assuming rollback. |
| 79 | Policy Hook | simulated-only | Fake device identity and policy gate read. No device approval from resource or prompt metadata. |
| 80 | Audit Hook | implemented | Hash-chained log records validated argument names, digests and dispositions. |
| 81 | Sandbox Device Rule Hook | simulated-only | Fake broker only. No USB, udev, or physical sandbox claims. |
| 82 | MCP Tool-Call Hook Layer | implemented | Phase 1 host pins the RC schema and version and gates dispatch. [mcp-tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) [mcp-sdk](https://github.com/modelcontextprotocol/python-sdk/releases/tag/v1.30.0) |
| 83 | Hardware Event Hook | simulated-only | Fake lock and dispatch events only. Named tool and hardware events unverified. |
| 84 | Firmware Lifecycle Hook | simulated-only | Before/after fake flash and independent state acceptance, with settling delay. |
| 85 | SCADA Tag-Read Hook | unverified | No verified original wrapper version or industrial connection. |
| 86 | Drone Telemetry Hook | rejected | No drone control or live telemetry in baseline. Exact wrapper claim remains unverified. |
| 87 | Vehicle CAN Hook | simulated-only | Synthetic frame codes only. No vehicle signals, protocol frames or diagnostics. |
| 88 | Quantum Execution Hook | wrapper-available | Qiskit Runtime publisher documents exposed primitives. No quantum execution integration. [qiskit](https://github.com/Qiskit/mcp-servers) |
| 89 | Grid Simulation Hook | wrapper-available | Wrappers documented. No output schema or lifecycle behavior reproduced here. [powermcp](https://github.com/Power-Agent/PowerMCP) [pypsa](https://github.com/open-energy-transition/pypsa-mcp) |
| 90 | PCB DRC Hook | unverified | KiCad CLI documents DRC. Automatic post-edit hooks need a verified wrapper. [kicad](https://docs.kicad.org/10.0/en/cli/cli.pdf) |
| 91 | RTL Review Hook | unverified | No pinned implementation or RTL run. |
| 92 | Synthesis Triage Hook | unverified | Underlying flow is documented. No exact triage skill verified. [openlane](https://github.com/AUCOHL/OpenLane/blob/main/Readme.md) |
| 93 | Cocotb Testbench Hook | unverified | A different wrapper documents cocotb. Exact named implementation and output remain unverified. [silica](https://pypi.org/project/silica-eda/) |
| 94 | OpenROAD Place-and-Route Hook | unverified | Underlying OpenROAD use is verified through OpenLane. Named hook and platform scope unverified. [openlane](https://github.com/AUCOHL/OpenLane/blob/main/Readme.md) |
| 95 | Kernel Roofline Hook | unverified | Identify a pinned benchmark skill and independent performance reference. |
| 96 | ASIC Flow Operator Hook | unverified | Underlying flow exists. No wrapper orchestration tested in baseline. [openlane](https://github.com/AUCOHL/OpenLane/blob/main/Readme.md) |
| 97 | Datasheet Digitisation Hook | unverified | Exact wrapper and extraction validation remain unverified. |
| 98 | Thermal Solver Hook | unverified | No source for the precise hook or simulator validation. |
| 99 | Field-Solver Hook | unverified | Confirm the exact server and supported numerical output. |
| 100 | Knowledge-Base Root Hook | unverified | No pinned wrapper or trusted knowledge-root integration. |
