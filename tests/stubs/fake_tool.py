"""A stub executable for tests: behaviour from argv and env (tests/stubs, never production).

Linked under a tool's name (ffmpeg, x265, ...) by the tests' `stub_path` fixture, which sets
STUB_NAME. Each variable below is read as STUB_<NAME>_<KEY> first, then STUB_<KEY>.
  --version              print "<STUB_VERSION_TEXT>" (env) and exit 0
  --info                 print STUB_INFO_TEXT (a vspipe --info block) and exit 0
  env STUB_EXIT          exit code (default 0)
  env STUB_STDERR_LINES  print this many numbered lines to stderr
  env STUB_EMIT_BYTES    write this many deterministic bytes to stdout (the vspipe role)
  env STUB_SINK          copy stdin to this file (the x265 role)
  env STUB_WRITE_AFTER   write a small file at the argv element after this flag (an output)
"""

import os
import sys
from pathlib import Path

name = os.environ.get("STUB_NAME", Path(sys.argv[0]).name)


def env(key: str, default: str = "") -> str:
    return os.environ.get(f"STUB_{name.upper().replace('-', '_')}_{key}",
                          os.environ.get(f"STUB_{key}", default))


if "--version" in sys.argv[1:] or "-version" in sys.argv[1:] or "-V" in sys.argv[1:]:
    print(env("VERSION_TEXT", f"{name} version 9.9-stub"))
    sys.exit(0)
if "--info" in sys.argv[1:]:
    print(env("INFO_TEXT", "Width: 1440\nHeight: 1080\nFrames: 1\nFPS: 24000/1001"))
    sys.exit(0)
for i in range(int(env("STDERR_LINES", "0"))):
    print(f"{name} stderr line {i}", file=sys.stderr)
emit = int(env("EMIT_BYTES", "0"))
if emit:
    block = bytes(range(256)) * 4096
    left = emit
    while left:
        chunk = block[: min(left, len(block))]
        sys.stdout.buffer.write(chunk)
        left -= len(chunk)
    sys.stdout.buffer.flush()
sink = env("SINK")
if sink:
    with open(sink, "wb") as fh:
        while True:
            data = sys.stdin.buffer.read(65536)
            if not data:
                break
            fh.write(data)
    with open(sink + ".argv", "w", encoding="utf-8") as fh:
        fh.write("\n".join(sys.argv[1:]))
write_after = env("WRITE_AFTER")
if write_after and write_after in sys.argv[1:-1]:
    Path(sys.argv[sys.argv.index(write_after) + 1]).write_bytes(name.encode())
sys.exit(int(env("EXIT", "0")))
