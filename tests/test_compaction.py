from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eng_harness.compaction.claude import hook_output
from eng_harness.compaction.mcp import MCPFrames, compact_result
from eng_harness.compaction.text import compact_text, parse_json

_LOG = "building generated module, collecting compiler output\n"
_JSON = json.dumps({"records": [{"index": i, "value": i * i} for i in range(40)]}, indent=4)
_ROOT = Path(__file__).resolve().parents[1]


def _cli(*args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    env = os.environ | {
        "PYTHONPATH": os.pathsep.join([str(_ROOT / "src"), os.environ.get("PYTHONPATH", "")]),
    }
    return subprocess.run(
        [sys.executable, "-m", "eng_harness.cli.main", *args],
        input=data,
        capture_output=True,
        env=env,
        timeout=20,
        check=False,
    )


def _frame(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode() + b"\n"


def test_logs_fold_repetition_but_keep_diagnostics_and_distinct_samples() -> None:
    warning = "warning: TIMING margin = -0.112 ns\n"
    samples = "point 1: 0.99534 pu\npoint 2: 0.99535 pu\n"
    output = _LOG * 40 + warning * 3 + samples + "result: completed\n"
    report = compact_text(output)
    assert len(report) < len(output) / 2
    assert "[previous line repeated 39 more times]" in report
    assert warning * 3 + samples + "result: completed\n" in report


def test_json_compaction_preserves_precise_numbers_and_escapes() -> None:
    source = _JSON[:-2] + ',\n "precision": 0.123456789012345678901234, "label": "a  b\\n"\n}'
    compact = compact_text(source, logs=False)
    assert len(compact) < len(source)
    assert parse_json(compact, precise=True) == parse_json(source, precise=True)
    assert "0.123456789012345678901234" in compact


@pytest.mark.parametrize(
    "source",
    ["short", _LOG * 10 + "\0", "[[ " + _LOG * 10, '{"a": 1, "a": 2}' + " " * 100],
)
def test_unknown_or_unsafe_formats_are_unchanged(source: str) -> None:
    assert compact_text(source) == source


def test_windows_line_endings_fold_but_lone_carriage_returns_do_not() -> None:
    source = (_LOG * 40 + "result: completed\n").replace("\n", "\r\n")
    report = compact_text(source)
    assert "[previous line repeated 39 more times]\r\n" in report
    assert report.endswith("result: completed\r\n")
    assert report.count("\n") == report.count("\r\n")
    for unsafe in (_LOG * 40 + "50%\r100%\n", source + _LOG):
        assert compact_text(unsafe) == unsafe


def test_compact_command_keeps_streams_and_failed_command_verbatim() -> None:
    script = f"import sys; print({_LOG!r} * 60, end=''); print('warning: detail', file=sys.stderr)"
    good = _cli("compact", "--", sys.executable, "-c", script)
    assert good.returncode == 0 and b"repeated 59 more times" in good.stdout
    assert good.stderr == f"warning: detail{os.linesep}".encode()
    bad = _cli("compact", "--", sys.executable, "-c", script + "; sys.exit(7)")
    assert bad.returncode == 7 and bad.stdout == (_LOG * 60).replace("\n", os.linesep).encode()
    assert bad.stderr == good.stderr
    assert _cli("compact", "--raw", "--", sys.executable, "-c", script).stdout == bad.stdout


def test_mcp_preserves_error_metadata_and_content_types() -> None:
    result = {
        "content": [
            {"type": "text", "text": _JSON},
            {"type": "image", "data": "AA", "mimeType": "image/png"},
        ],
        "structuredContent": {"x": 3},
        "_meta": {"trace": "fixture"},
    }
    compact = compact_result(result)
    assert len(compact["content"][0]["text"]) < len(_JSON)
    assert json.loads(compact["content"][0]["text"]) == json.loads(_JSON)
    assert compact["content"][1] == result["content"][1]
    assert compact["structuredContent"] == result["structuredContent"]
    assert compact["_meta"] == result["_meta"]
    failing = result | {"isError": True}
    assert compact_result(failing) is failing
    unknown = {"content": [{"type": "text", "text": _LOG * 15}]}
    assert compact_result(unknown) is unknown
    assert compact_result(unknown, logs=True) != unknown


def test_frame_filter_preserves_non_tool_messages_and_precise_fields() -> None:
    session = MCPFrames()
    data = {"jsonrpc": "2.0", "id": 42, "result": {"content": [{"type": "text", "text": _JSON}]}}
    reply = _frame(data)
    assert session.response(reply) == reply
    session.observe(_frame({"jsonrpc": "2.0", "id": 42, "method": "tools/list"}))
    assert session.response(reply) == reply
    session.observe(
        _frame({"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": {"name": "demo"}})
    )
    fine = reply.replace(b'"result": {', b'"result": {"_meta": {"v": 0.12345678901234567890123},')
    assert session.response(fine) == fine
    session.observe(
        _frame({"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": {"name": "demo"}})
    )
    session.observe(
        _frame({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 42}})
    )
    assert session.response(reply) == reply


def test_stdio_proxy_runs_real_child_and_preserves_protocol_shape(tmp_path: Path) -> None:
    server = tmp_path / "server.py"
    server.write_text(
        """import json
import sys
for line in sys.stdin:
    request = json.loads(line)
    if request["method"] == "initialize":
        print('{"jsonrpc": "2.0","id": 1,"result": {"protocolVersion":"2025-11-25"}}', flush=True)
        continue
    content = [{"type":"text","text":("compiling generated testbench\\n" * 60)}]
    result = {"content": content, "structuredContent":{"passed":True}, "isError":False}
    print(json.dumps({"jsonrpc":"2.0","id":request["id"],"result": result}),flush=True)
""",
        encoding="utf-8",
    )
    sent = _frame({"jsonrpc": "2.0", "id": 1, "method": "initialize"}) + _frame(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "compile"}}
    )
    run = _cli("compact-mcp", "--log-tool", "compile", "--", sys.executable, str(server), data=sent)
    assert run.returncode == 0, run.stderr.decode()
    init, reply = run.stdout.splitlines()
    assert init == b'{"jsonrpc": "2.0","id": 1,"result": {"protocolVersion":"2025-11-25"}}'
    result = json.loads(reply)["result"]
    assert result["structuredContent"] == {"passed": True}
    assert result["isError"] is False
    assert "repeated 59 more times" in result["content"][0]["text"]


def test_claude_hook_preserves_failure_and_replaces_success_shape() -> None:
    response = {"stdout": _LOG * 30, "stderr": "warning", "interrupted": False, "isImage": False}
    event = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "verilator --lint-only counter.sv"},
        "tool_response": response,
    }
    replacement = hook_output(event)
    assert replacement is not None
    body = replacement["hookSpecificOutput"]["updatedToolOutput"]
    assert len(body["stdout"]) < len(response["stdout"]) and body["stderr"] == "warning"
    assert hook_output(event | {"hook_event_name": "PostToolUseFailure"}) is None
    assert hook_output(event | {"tool_response": response | {"exitCode": 1}}) is None
    assert hook_output(event | {"tool_input": {"command": "verilator x.sv | cat"}}) is None
    assert not _cli("compact-hook", data=b"not a hook").stdout


@pytest.mark.skipif(os.name != "posix", reason="POSIX PATH shims")
def test_generated_shim_preserves_arguments_and_forwards_exit(tmp_path: Path) -> None:
    bin_dir = tmp_path / "tools"
    bin_dir.mkdir()
    tool = bin_dir / "verilator"
    tool.write_text(
        f"#!/bin/sh\n[ \"$1\" = 'two words' ] || exit 17\ni=0\n"
        f"while [ \"$i\" -lt 30 ]; do printf '%s\\n' '{_LOG.strip()}'; i=$((i+1)); done\n"
    )
    tool.chmod(0o755)
    env = os.environ | {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": os.pathsep.join([str(_ROOT / "src"), os.environ.get("PYTHONPATH", "")]),
    }
    shims = tmp_path / "shims"
    setup = subprocess.run(
        [
            sys.executable,
            "-m",
            "eng_harness.cli.main",
            "compact-shims",
            "--program",
            "verilator",
            str(shims),
        ],
        env=env,
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert setup.returncode == 0, setup.stderr.decode()
    raw = subprocess.run(
        [str(shims / "verilator"), "two words"],
        env=env,
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert raw.returncode == 0 and b"repeated 29 more times" in raw.stdout


def test_claude_mcp_hook_respects_documented_text_and_content_list_shapes() -> None:
    event = {"hook_event_name": "PostToolUse", "tool_name": "mcp__test__query"}
    protected = {"content": [{"type": "text", "text": _JSON}], "structuredContent": {"rows": []}}
    assert hook_output(event | {"tool_response": protected}) is None
    blocks = protected["content"]
    replacement = hook_output(event | {"tool_response": blocks})
    assert replacement is not None
    updated = replacement["hookSpecificOutput"]["updatedToolOutput"]
    assert isinstance(updated, list) and len(updated[0]["text"]) < len(_JSON)
    as_text = hook_output(event | {"tool_response": _JSON})
    assert as_text is not None
    assert json.loads(as_text["hookSpecificOutput"]["updatedToolOutput"]) == json.loads(_JSON)


def test_relay_interoperates_with_mcp_sdk_client_and_server() -> None:
    import asyncio

    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client

    async def run() -> None:
        relay_args = [
            "-m",
            "eng_harness.cli.main",
            "compact-mcp",
            "--",
            sys.executable,
            "-m",
            "eng_harness.execution.mcp_server",
        ]
        env = {
            "PYTHONPATH": os.pathsep.join(
                [str(_ROOT / "src"), *[p for p in sys.path if Path(p).is_absolute()]]
            )
        }
        async with (
            stdio_client(
                StdioServerParameters(command=sys.executable, args=relay_args, env=env)
            ) as (read, write),
            ClientSession(read, write) as session,
        ):
            initialized = await session.initialize()
            assert initialized.capabilities.tools is not None
            listed = await session.list_tools()
            assert [tool.name for tool in listed.tools] == ["spice_rc"]
            result = await session.call_tool(
                "spice_rc",
                {"voltage_v": 5, "resistance_ohm": 1000, "capacitance_f": 1e-6},
            )
            assert result.structuredContent is not None
            assert result.structuredContent["exit_code"] == 0
            assert len(result.content) == 1 and isinstance(result.content[0], types.TextContent)
            assert json.loads(result.content[0].text) == result.structuredContent

    asyncio.run(asyncio.wait_for(run(), timeout=15))
