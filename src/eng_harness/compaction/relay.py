"""Stdio MCP relay with byte-for-byte passthrough for ineligible frames."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress

from eng_harness.compaction.mcp import MCPFrames
from eng_harness.compaction.terminal import exit_code
from eng_harness.compaction.text import MAX_BYTES

_CHUNK = 65536


def _write(fd: int, data: bytes | bytearray) -> None:
    remaining = memoryview(data)
    while remaining:
        remaining = remaining[os.write(fd, remaining) :]


def _pipe(source: int, target: int, transform: Callable[[bytes], bytes]) -> None:
    pending = bytearray()
    oversized = False
    while chunk := os.read(source, _CHUNK):
        start = 0
        while start < len(chunk):
            newline = chunk.find(b"\n", start)
            end = len(chunk) if newline == -1 else newline + 1
            part = chunk[start:end]
            if oversized:
                _write(target, part)
            elif len(pending) + len(part) > MAX_BYTES:
                _write(target, pending)
                pending.clear()
                _write(target, part)
                oversized = True
            else:
                pending.extend(part)
                if newline != -1:
                    _write(target, transform(bytes(pending)))
                    pending.clear()
            if newline != -1:
                oversized = False
            start = end
    if pending:
        _write(target, pending)


def relay(args: Sequence[str], *, log_tools: frozenset[str] = frozenset()) -> int:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    try:
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    except FileNotFoundError:
        print(f"eng-harness: MCP executable not found: {args[0]}", file=sys.stderr)
        return 127
    except PermissionError as exc:
        print(f"eng-harness: {exc}", file=sys.stderr)
        return 126

    frames = MCPFrames(log_tools)
    writer, reader = child.stdin, child.stdout
    assert writer is not None and reader is not None

    def to_server(raw: bytes) -> bytes:
        frames.observe(raw)
        return raw

    def send() -> None:
        with writer, suppress(BrokenPipeError, OSError):
            _pipe(sys.stdin.fileno(), writer.fileno(), to_server)

    threading.Thread(target=send, daemon=True, name="mcp-input").start()
    try:
        with reader:
            _pipe(reader.fileno(), sys.stdout.fileno(), frames.response)
        return exit_code(child.wait(timeout=5))
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 141
    except subprocess.TimeoutExpired:
        return 1
    finally:
        if child.poll() is None:
            with suppress(ProcessLookupError):
                child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
