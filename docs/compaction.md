# Automatic terminal and MCP output compaction

Put a deterministic filter between a tool and the agent. Repeated log lines collapse to one line
and a repetition count. Declared terminal logs also collapse passing-test progress and remove
display color codes. JSON text loses insignificant whitespace while preserving number lexemes,
ordering, escaped strings, and all data. The filter uses local code and no model requests.

## Terminal output

Use a direct wrapper for one command.

```bash
eng-harness compact -- verilator --lint-only counter.sv
eng-harness compact --raw -- verilator --lint-only counter.sv
```

For automatic filtering in a terminal or coding-agent shell, generate wrappers once in a directory
you own, then put it on that shell's PATH. The generator captures the current executable paths and
prints the export line. Open or launch the agent in the configured shell so it inherits the PATH.

```bash
eng-harness compact-shims "$PWD/.eng-harness/shims"
export PATH="$PWD/.eng-harness/shims:$PATH"
verilator --lint-only counter.sv
```

The wrappers cover installed ngspice, Icarus Verilog, Verilator, Yosys, OpenDSS and pytest launchers.
Use repeated `--program` flags to scope coverage. Shims preserve argument boundaries and invoke the
discovered tool directly. There is no command rewriting or approval hook. Existing shell tools
still apply their normal permissions. Use the real executable by absolute path when you want to
bypass a wrapper. A successful noninteractive command can buffer stdout until it exits. Stderr stays
live, exit codes are preserved, and failed commands or interactive stdout pass through verbatim.
Outputs over 2 MiB and ambiguous or binary data pass through. Raw output is not stored persistently.

## MCP results

Install the stdio relay in a host's MCP server configuration. Keep the original server command and
its arguments after `--`. The relay runs that same server with its inherited environment. It forwards
initialization, discovery, notifications, requests and non-tool results without rewriting them.
Only a matched, successful `tools/call` response can be compacted. The relay preserves
`structuredContent`, metadata, errors, and non-text blocks. JSON text blocks retain every value.
Use `--log-tool NAME` only for upstream tool names whose text blocks are display logs.
File contents and plain-text results retain their text by default.

```toml
[mcp_servers.engineering]
command = "eng-harness"
args = ["compact-mcp", "--", "python", "-m", "eng_harness.execution.mcp_server"]
```

Use your existing server's actual command and arguments when wrapping another server. This relay is
for stdio MCP. An HTTP-only server requires its host's output hook or an existing stdio bridge.
The relay forwards MCP message IDs and does not synthesize authorization, tools, or resources.
[Official MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

Claude Code can compact terminal and MCP outputs in one place by adding the
[PostToolUse example](../examples/compaction/claude-hooks.json) to its settings. Merge the hook with
existing entries. The terminal hook handles known diagnostic commands and successful Bash results.
For display-only MCP logs, add `--log-tool mcp__SERVER__TOOL` to the hook command. The hook can
replace MCP text or content-block lists. Use the relay for full MCP result objects so the agent
keeps access to fields such as structured data and metadata.
[Claude Code hook reference](https://code.claude.com/docs/en/hooks#posttooluse)

## Verify savings

Run `python scripts/benchmark_compaction.py` to measure the sample byte-preserving and display
filters using the same `o200k_base` tokenizer as the prompt benchmark. The fixture includes both
text and structured data in the MCP count. The runtime accepts a change only when it saves at least
32 UTF-8 bytes. Actual token savings vary with output shape and provider tokenizer.
