"""Export a running lab to the JSON the public demo replays. python -m lab.snapshot > web/public/snapshot.json"""
import json
import os
import sys
import urllib.request


def main():
    url = os.environ.get("LAB_URL", "http://127.0.0.1:8000")

    def get(path):
        with urllib.request.urlopen(url + path, timeout=15) as r:
            return json.load(r)

    runs = get("/api/runs?limit=500")
    details = {r["id"]: get(f"/api/runs/{r['id']}") for r in runs}
    for d in details.values():  # keep the file small: stats are computed, raw samples are not needed
        result = d.get("result") or {}
        d["result"] = {"log": result.get("log", ""), "synthetic": result.get("synthetic", False)}
    json.dump({"runs": runs, "devices": get("/api/devices"), "inventory": get("/api/inventory"),
               "gates": get("/api/gates"),
               "details": details}, sys.stdout, separators=(",", ":"))


if __name__ == "__main__":
    main()
