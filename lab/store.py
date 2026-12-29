"""All SQL lives here. Scheduling rules are enforced inside transactions."""
import hashlib
import hmac
import json
import os
import pathlib
import secrets

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import pvt
from .diagnose import diagnose
from .signing import sign

LEASE_SECONDS = int(os.environ.get("LAB_LEASE_SECONDS", "30"))
QUARANTINE_AFTER = 3


def connect(url=None):
    return psycopg.connect(url or os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True)


def init(db):
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(1)")
        db.execute((pathlib.Path(__file__).parent / "schema.sql").read_text())


def audit(db, actor, action, detail=""):
    db.execute("INSERT INTO audit(actor, action, detail) VALUES (%s,%s,%s)", (actor, action, detail))


def add_build(db, version, git_sha, slowdown=0.0):
    db.execute("INSERT INTO builds(version, git_sha, slowdown) VALUES (%s,%s,%s) ON CONFLICT (version) DO NOTHING",
               (version, git_sha, slowdown))
    row = db.execute("SELECT * FROM builds WHERE version=%s", (version,)).fetchone()
    if row["git_sha"] != git_sha or abs(row["slowdown"] - slowdown) > 1e-6:
        raise ValueError(f"build {version} already exists with different contents")
    return row


def add_device(db, device_id, kind, corner):
    db.execute("INSERT INTO devices(id, kind, corner) VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING",
               (device_id, kind, corner))


def schedule(db, build_id, batch, kind="sim", priority=0, points=None):
    """Queue a matrix. Calling twice with the same batch adds nothing."""
    points = points or (pvt.matrix() if kind == "sim" else [("TT", 0.75, 25.0)])
    added = 0
    with db.transaction():
        for corner, voltage, temp in points:
            added += db.execute(
                "INSERT INTO runs(build_id, kind, corner, voltage, temp_c, priority, batch) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (build_id, kind, corner, voltage, temp, priority, batch)).rowcount
    return added


def reap(db):
    """Lease ran out: the agent is gone. Requeue, or give up after max_attempts."""
    with db.transaction():
        lost = db.execute(
            "SELECT id, device_id, attempts, max_attempts FROM runs "
            "WHERE state='running' AND lease_expires < now() FOR UPDATE SKIP LOCKED").fetchall()
        for r in lost:
            state = "queued" if r["attempts"] < r["max_attempts"] else "error"
            db.execute("UPDATE runs SET state=%s, lease_token=NULL, lease_expires=NULL, "
                       "finished=CASE WHEN %s='error' THEN now() END WHERE id=%s", (state, state, r["id"]))
            db.execute("UPDATE devices SET state='available' WHERE id=%s AND state='busy'", (r["device_id"],))
            audit(db, "scheduler", "lease_expired", f"run {r['id']} -> {state}")
    return len(lost)


def claim(db, device_id):
    """Give this device the highest priority run it can do, or None."""
    reap(db)
    with db.transaction():
        dev = db.execute("SELECT * FROM devices WHERE id=%s FOR UPDATE", (device_id,)).fetchone()
        if not dev:
            raise KeyError(device_id)
        if dev["state"] != "available":
            return None
        run = db.execute(
            "SELECT r.id FROM runs r WHERE r.state='queued' AND r.kind=%s AND r.corner=%s "
            "ORDER BY r.priority DESC, r.id LIMIT 1 FOR UPDATE SKIP LOCKED",
            (dev["kind"], dev["corner"])).fetchone()
        if not run:
            return None
        token = secrets.token_hex(16)
        db.execute("UPDATE runs SET state='running', device_id=%s, lease_token=%s, attempts=attempts+1, "
                   "started=now(), lease_expires=now() + make_interval(secs => %s) WHERE id=%s",
                   (device_id, token, LEASE_SECONDS, run["id"]))
        db.execute("UPDATE devices SET state='busy' WHERE id=%s", (device_id,))
        return db.execute("SELECT r.*, b.version, b.git_sha, b.slowdown FROM runs r "
                          "JOIN builds b ON b.id=r.build_id WHERE r.id=%s", (run["id"],)).fetchone()


def heartbeat(db, run_id, token):
    return db.execute("UPDATE runs SET lease_expires=now() + make_interval(secs => %s) "
                      "WHERE id=%s AND lease_token=%s AND state='running' AND lease_expires >= now()",
                      (LEASE_SECONDS, run_id, token)).rowcount == 1


class Stale(Exception):
    pass


def complete(db, run_id, token, body, signature, key):
    """Accept a result once. Wrong signature, old lease or a second different result is refused."""
    if not hmac.compare_digest(sign(key, run_id, token, body), signature):
        audit(db, "scheduler", "bad_signature", f"run {run_id}")
        raise PermissionError("signature does not match")
    payload = json.loads(body)
    digest = hashlib.sha256(body).hexdigest()
    with db.transaction():
        run = db.execute("SELECT * FROM runs WHERE id=%s FOR UPDATE", (run_id,)).fetchone()
        if run and run["digest"] == digest and run["lease_token"] == token:
            return run["state"]  # same result sent again
        if not run or run["state"] != "running" or run["lease_token"] != token:
            raise Stale("lease is no longer yours")
        if db.execute("SELECT %s < now() AS late", (run["lease_expires"],)).fetchone()["late"]:
            raise Stale("lease expired")
        sha = db.execute("SELECT git_sha FROM builds WHERE id=%s", (run["build_id"],)).fetchone()["git_sha"]
        passed = bool(payload.get("passed"))
        log = str(payload.get("log", ""))
        if payload.get("git_sha") != sha:
            passed = False
            log += f"\nartifact not found: agent ran {payload.get('git_sha')}, expected {sha}"
            payload["log"] = log
        state = "passed" if passed else "failed"
        diagnosis = None if passed else diagnose(log)
        db.execute("UPDATE runs SET state=%s, result=%s, digest=%s, diagnosis=%s, finished=now(), "
                   "lease_expires=NULL WHERE id=%s",
                   (state, Jsonb(payload), digest, Jsonb(diagnosis) if diagnosis else None, run_id))
        _release(db, run["device_id"], diagnosis)
    return state


def _release(db, device_id, diagnosis):
    # Only failures that point at the bench count against the device. Bad firmware does not.
    bench = diagnosis and diagnosis["category"] in ("equipment", "communication")
    streak = db.execute("UPDATE devices SET fail_streak = CASE WHEN %s THEN fail_streak+1 ELSE 0 END "
                        "WHERE id=%s RETURNING fail_streak", (bool(bench), device_id)).fetchone()["fail_streak"]
    state = "quarantined" if streak >= QUARANTINE_AFTER else "available"
    db.execute("UPDATE devices SET state=%s WHERE id=%s", (state, device_id))
    if state == "quarantined":
        audit(db, "scheduler", "quarantine", device_id)


def unquarantine(db, device_id, approver, reason):
    if not approver.strip() or not reason.strip():
        raise ValueError("approver and reason are required")
    with db.transaction():
        n = db.execute("UPDATE devices SET state='available', fail_streak=0, note=%s "
                       "WHERE id=%s AND state='quarantined'", (reason, device_id)).rowcount
        if not n:
            raise Stale("device is not quarantined")
        audit(db, approver, "unquarantine", f"{device_id}: {reason}")


def cancel(db, run_id, actor="operator"):
    with db.transaction():
        r = db.execute("SELECT state, device_id FROM runs WHERE id=%s FOR UPDATE", (run_id,)).fetchone()
        if not r or r["state"] not in ("queued", "running"):
            raise Stale("only queued or running runs can be cancelled")
        db.execute("UPDATE runs SET state='cancelled', lease_token=NULL, finished=now() WHERE id=%s", (run_id,))
        db.execute("UPDATE devices SET state='available' WHERE id=%s AND state='busy'", (r["device_id"],))
        audit(db, actor, "cancel", f"run {run_id}")


def gate(db, batch):
    """Compare a finished batch with the last known-good build. Promote only if clean."""
    runs = db.execute("SELECT * FROM runs WHERE batch=%s ORDER BY id", (batch,)).fetchall()
    if not runs:
        raise KeyError(batch)
    if any(r["state"] in ("queued", "running") for r in runs):
        return {"batch": batch, "verdict": "pending", "problems": []}
    build_id = runs[0]["build_id"]
    good = db.execute("SELECT * FROM builds WHERE known_good AND id<>%s ORDER BY id DESC LIMIT 1",
                      (build_id,)).fetchone()
    problems = [{"run": r["id"], "point": [r["corner"], r["voltage"], r["temp_c"]], "why": r["state"]}
                for r in runs if r["state"] != "passed"]
    baseline = {}
    if good:
        for r in db.execute("SELECT * FROM runs WHERE build_id=%s AND state='passed' ORDER BY id", (good["id"],)):
            baseline[(r["kind"], r["corner"], r["voltage"], r["temp_c"])] = r["result"]
    for r in runs:
        old = baseline.get((r["kind"], r["corner"], r["voltage"], r["temp_c"]))
        new = r["result"] or {}
        if r["state"] != "passed" or not old or "latency_us" not in new:
            continue
        for metric, up in (("latency_us", False), ("fmax_mhz", True), ("power_w", False)):
            if pvt.regressed(old[metric], new[metric], higher_is_better=up):
                problems.append({"run": r["id"], "point": [r["corner"], r["voltage"], r["temp_c"]],
                                 "why": f"{metric} regressed vs {good['version']}"})
    verdict = "rejected" if problems else "promoted"
    with db.transaction():
        if verdict == "promoted":
            db.execute("UPDATE builds SET known_good=true WHERE id=%s", (build_id,))
        audit(db, "gate", verdict, f"batch {batch}")
        report = {"batch": batch, "verdict": verdict, "baseline": good["version"] if good else None,
                  "runs": len(runs), "problems": problems}
        db.execute("INSERT INTO gates(batch, report) VALUES (%s,%s) "
                   "ON CONFLICT (batch) DO UPDATE SET report=EXCLUDED.report", (batch, Jsonb(report)))
    return report
