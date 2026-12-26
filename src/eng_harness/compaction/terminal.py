"""Wrap a local command without a shell and compact successful captured stdout."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from tempfile import TemporaryFile

from eng_harness.compaction.text import MAX_BYTES, compact_text


def exit_code(result: int) -> int:
    return result if result >= 0 else 128 - result


def compact_command(args: Sequence[str], *, raw: bool = False) -> int:
    try:
        if raw or sys.stdout.isatty():
            return exit_code(subprocess.run(args, check=False).returncode)
        # A disk-backed stream bounds memory and leaves stderr live on its original channel.
        try:
            capture = TemporaryFile(mode="w+b")
        except OSError:
            return exit_code(subprocess.run(args, check=False).returncode)
        with capture as captured:
            child = subprocess.run(args, stdout=captured, check=False)
            length = captured.tell()
            captured.seek(0)
            if child.returncode == 0 and 0 < length <= MAX_BYTES:
                data = captured.read()
                try:
                    output = compact_text(data.decode("utf-8")).encode("utf-8")
                except UnicodeError:
                    output = data
                sys.stdout.buffer.write(output)
            else:
                while chunk := captured.read(65536):
                    sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
            return exit_code(child.returncode)
    except FileNotFoundError:
        print(f"eng-harness: command not found: {args[0]}", file=sys.stderr)
        return 127
    except PermissionError as exc:
        print(f"eng-harness: {exc}", file=sys.stderr)
        return 126
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 141
