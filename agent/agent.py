"""Validation agent. Claims a run, drives the bench, runs the test, signs and posts the result.

Standard library only, so it runs on a Linux or Windows lab host as is.
"""
import argparse
import json
import os
import pathlib
import platform
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from lab import instruments, pvt, signing  # noqa: E402


class Api:
    def __init__(self, url, token):
        self.url, self.token = url.rstrip("/"), token

    def post(self, path, data=None, headers=()):
        body = data if isinstance(data, bytes) else json.dumps(data or {}).encode()
        req = urllib.request.Request(self.url + path, body, {
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json", **dict(headers)})
        with urllib.request.urlopen(req, timeout=15) as r:
            text = r.read()
            return json.loads(text) if text else None


def run_sim(run, bench):
    bench.set_point(run["voltage"], run["temp_c"])
    try:
        data = pvt.measure(run["corner"], run["voltage"], run["temp_c"], run["slowdown"])
    finally:
        bench.off()
    passed = data["error_rate"] == 0
    data.update(passed=passed, log="\n".join([
        f"set point {run['voltage']} V {run['temp_c']} C corner {run['corner']} (synthetic)",
        "all samples passed" if passed else
        f"timing margin below limit: {data['timing_margin']}, error rate {data['error_rate']}"]))
    return data


def run_qemu(run, elf):
    """Boot the real firmware image and read its test summary off the UART."""
    if not elf or not pathlib.Path(elf).is_file():
        return {"passed": False, "log": f"artifact not found: {elf}"}
    try:
        p = subprocess.run(["qemu-system-arm", "-M", "mps2-an385", "-cpu", "cortex-m3", "-nographic",
                            "-semihosting-config", "enable=on,target=native", "-kernel", str(elf)],
                           capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return {"passed": False, "log": "toolchain missing: qemu-system-arm"}
    except subprocess.TimeoutExpired:
        return {"passed": False, "log": "boot failed: timeout after 60s"}
    out = p.stdout + p.stderr
    passed = p.returncode == 0 and "HWTEST:" in out and "[FAIL]" not in out
    if "HWTEST:" not in out:
        out += "\nboot failed: no HWTEST summary on UART"
    return {"passed": passed, "synthetic": False, "log": out[-20000:]}


def work_once(api, device, bench, elf, sha):
    run = api.post(f"/api/devices/{device}/claim")
    if not run:
        return None
    done = threading.Event()

    def beat():
        while not done.wait(5):
            try:
                api.post(f"/api/runs/{run['id']}/heartbeat", {"lease_token": run["lease_token"]})
            except urllib.error.URLError as e:
                print(f"heartbeat missed: {e}", file=sys.stderr)

    threading.Thread(target=beat, daemon=True).start()
    try:
        try:
            result = run_sim(run, bench) if run["kind"] == "sim" else run_qemu(run, elf)
        except (RuntimeError, ValueError, OSError) as e:
            result = {"passed": False, "log": f"instrument offline: {e}"}
        # qemu runs report the SHA the image was really built from; sim runs have no image
        result["git_sha"] = sha if run["kind"] == "qemu" else run["git_sha"]
        result["agent_os"] = platform.system()
        body = json.dumps(result).encode()
        state = api.post(f"/api/runs/{run['id']}/result", body, {
            "X-Lease-Token": run["lease_token"],
            "X-Signature": signing.sign(api.token, run["id"], run["lease_token"], body)}.items())
        print(f"{device}: run {run['id']} {state['state']}", flush=True)
        return state["state"]
    finally:
        done.set()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("devices", nargs="+", help="id:kind:corner, for example sim-tt-1:sim:TT")
    ap.add_argument("--url", default=os.environ.get("LAB_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--elf", default=os.environ.get("LAB_ELF"), help="firmware image for qemu devices")
    ap.add_argument("--sha", default=os.environ.get("LAB_ELF_SHA", "unknown"), help="git SHA the image was built from")
    ap.add_argument("--once", action="store_true", help="exit when the queue is empty")
    a = ap.parse_args()
    token = os.environ.get("LAB_TOKEN") or sys.exit("set LAB_TOKEN")
    api = Api(a.url, token)
    server, _ = instruments.serve()

    def worker(spec):
        device, kind, corner = spec.split(":")
        api.post("/api/devices", {"id": device, "kind": kind, "corner": corner})
        bench = instruments.Client("127.0.0.1", server.server_address[1])
        while True:
            try:
                state = work_once(api, device, bench, a.elf, a.sha)
            except urllib.error.URLError as e:
                print(f"{device}: {e}", file=sys.stderr)
                state = None
                if a.once:
                    raise
            if state is None:
                if a.once:
                    return
                time.sleep(2)

    for spec in a.devices:
        if len(spec.split(":")) != 3:
            sys.exit(f"bad device {spec!r}: use id:kind:corner")
    errors = []

    def guarded(spec):
        try:
            worker(spec)
        except Exception as e:  # report, then fail the process
            errors.append(f"{spec}: {e}")

    threads = [threading.Thread(target=guarded, args=(s,), daemon=True) for s in a.devices]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        sys.exit("\n".join(errors))


if __name__ == "__main__":
    main()
