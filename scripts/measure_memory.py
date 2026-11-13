#!/usr/bin/env python3
"""Measure the real memory of the local stack while a command runs (macOS).

RSS undercounts MLX and MPS: model weights live in GPU memory (IOAccelerator), which `ps` does not show.
`footprint` reports the physical footprint including GPU allocations, so this script samples it.

    uv run python scripts/measure_memory.py -- uv run owler --home /tmp/owler-mem demo --live

Samples every --interval seconds: the footprint of each oMLX server process, the footprint of the command and all
its children (the in-process categorizer runs there), and system-wide wired + compressed memory from vm_stat.
Prints one JSON object with peaks, means and the command's exit code.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time

MB = 1024 * 1024


def footprint_mb(pid: int) -> float | None:
    try:
        out = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=20).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    m = re.search(r"Footprint:\s+([\d.]+)\s+(KB|MB|GB)", out)
    if not m:
        return None
    return float(m.group(1)) * {"KB": 1 / 1024, "MB": 1, "GB": 1024}[m.group(2)]


def descendants(pid: int) -> list[int]:
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        kids = subprocess.run(["pgrep", "-P", str(p)], capture_output=True, text=True, check=False).stdout.split()
        for k in map(int, kids):
            out.append(k)
            todo.append(k)
    return out


def pids_matching(pattern: str) -> list[int]:
    return [int(p) for p in subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, check=False).stdout.split()]


def vm_mb() -> dict:
    out = subprocess.run(["vm_stat"], capture_output=True, text=True, check=False).stdout
    page = int(re.search(r"page size of (\d+) bytes", out).group(1))
    val = lambda k: int(re.search(rf"{k}:\s+(\d+)", out).group(1)) * page / MB
    return {"wired": val("Pages wired down"), "compressed": val("Pages occupied by compressor"), "free": val("Pages free")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--server", default="omlx-server", help="pgrep -f pattern for the model server")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("give a command after --")

    servers = pids_matching(a.server)
    series = {"server": [], "command": [], "wired": [], "compressed": []}
    base = {"server": sum(filter(None, map(footprint_mb, servers))), **vm_mb()}
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while proc.poll() is None:
        series["server"].append(sum(filter(None, map(footprint_mb, servers))))
        tree = [proc.pid] + descendants(proc.pid)
        series["command"].append(max([0.0] + [f for f in map(footprint_mb, tree) if f]))
        vm = vm_mb()
        series["wired"].append(vm["wired"])
        series["compressed"].append(vm["compressed"])
        time.sleep(a.interval)
    stat = lambda xs: {"peak_mb": round(max(xs), 1), "mean_mb": round(sum(xs) / len(xs), 1)} if xs else None
    res = {
        "command": " ".join(cmd), "exit_code": proc.returncode, "seconds": round(time.time() - t0, 1),
        "samples": len(series["server"]), "server_pids": servers,
        "before": {k: round(v, 1) for k, v in base.items()},
        "server_footprint": stat(series["server"]),
        "command_largest_process_footprint": stat(series["command"]),
        "system_wired": stat(series["wired"]), "system_compressed": stat(series["compressed"]),
        "total_ram_mb": int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=False).stdout) // MB,
    }
    print(json.dumps(res, indent=2))
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
