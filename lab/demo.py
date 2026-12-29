"""Run the story end to end against a live API: good build, then a slower one that gets rejected."""
import json
import os
import subprocess
import sys
import time
import urllib.request

from agent.agent import Api

DEVICES = ["sim-tt-1:sim:TT", "sim-tt-2:sim:TT", "sim-ff-1:sim:FF", "sim-ss-1:sim:SS"]


def main():
    url = os.environ.get("LAB_URL", "http://127.0.0.1:8000")
    api = Api(url, os.environ["LAB_TOKEN"])
    sha = os.environ.get("LAB_ELF_SHA", "0000000")
    elf = os.environ.get("LAB_ELF")
    devices = DEVICES + (["qemu-m3-1:qemu:TT"] if elf else [])
    stamp = int(time.time())
    builds = [(f"fw-1.0.{stamp}", 0.0), (f"fw-1.1.{stamp}", 0.06)]
    for part, qty, low in (("changeover kit A", 2, 1), ("USB-UART cable", 1, 4), ("ESD wrist strap", 9, 5)):
        api.post("/api/inventory", {"part": part, "qty": qty, "min_qty": low})
    for version, slowdown in builds:
        b = api.post("/api/builds", {"version": version, "git_sha": sha, "slowdown": slowdown})
        api.post("/api/schedule", {"build_id": b["id"], "batch": version})
        if elf:
            api.post("/api/schedule", {"build_id": b["id"], "batch": version, "kind": "qemu", "priority": 10})
        subprocess.run([sys.executable, "-m", "agent.agent", "--once", "--url", url, *devices], check=True,
                       stdout=subprocess.DEVNULL)
        verdict = api.post(f"/api/batches/{version}/gate")
        print(f"{version}: {verdict['verdict']}, {verdict['runs']} runs, {len(verdict['problems'])} problems")
        for p in verdict["problems"][:4]:
            print(f"  run {p['run']} {p['point']}: {p['why']}")
    with urllib.request.urlopen(url + "/api/runs?limit=1") as r:
        print("latest run:", json.load(r)[0]["id"])


if __name__ == "__main__":
    main()
