import json
import threading

import pytest

from lab import pvt, store
from tests.conftest import URL

KEY = "k" * 32


def one(db, n_devices=1, points=(("TT", 0.75, 25.0),)):
    build = store.add_build(db, "v1", "abc123")
    store.schedule(db, build["id"], "b1", points=list(points))
    for i in range(n_devices):
        store.add_device(db, f"d{i}", "sim", "TT")
    return build


def finish(db, run, passed=True, log="ok", sha="abc123", **extra):
    body = json.dumps({"passed": passed, "log": log, "git_sha": sha, **extra}).encode()
    sig = store.sign(KEY, run["id"], run["lease_token"], body)
    return store.complete(db, run["id"], run["lease_token"], body, sig, KEY)


def test_scheduling_the_same_batch_twice_adds_nothing(db):
    b = one(db)
    assert store.schedule(db, b["id"], "b1", points=[("TT", 0.75, 25.0)]) == 0


def test_eight_devices_race_for_one_run_and_one_wins(db):
    one(db, n_devices=8)
    wins, barrier = [], threading.Barrier(8)

    def go(i):
        with store.connect(URL) as c:
            barrier.wait()
            if store.claim(c, f"d{i}"):
                wins.append(i)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(wins) == 1


def test_priority_then_age_and_corner_affinity(db):
    one(db)
    b = store.add_build(db, "v2", "abc123")
    store.schedule(db, b["id"], "urgent", priority=5, points=[("TT", 0.75, 25.0)])
    store.schedule(db, b["id"], "slow", priority=9, points=[("SS", 0.75, 25.0)])
    assert store.claim(db, "d0")["batch"] == "urgent"


def test_lost_agent_is_requeued_and_its_late_result_refused(db):
    one(db, n_devices=2)
    old = store.claim(db, "d0")
    db.execute("UPDATE runs SET lease_expires = now() - interval '1 second'")
    assert not store.heartbeat(db, old["id"], old["lease_token"])
    new = store.claim(db, "d1")
    assert new["id"] == old["id"] and new["attempts"] == 2
    with pytest.raises(store.Stale):
        finish(db, old)
    assert finish(db, new) == "passed"


def test_gives_up_after_max_attempts(db):
    one(db)
    for _ in range(3):
        assert store.claim(db, "d0")
        db.execute("UPDATE runs SET lease_expires = now() - interval '1 second'")
        store.reap(db)
    assert db.execute("SELECT state FROM runs").fetchone()["state"] == "error"


def test_tampered_result_is_refused_and_resend_is_idempotent(db):
    one(db)
    run = store.claim(db, "d0")
    with pytest.raises(PermissionError):
        store.complete(db, run["id"], run["lease_token"], b'{"passed": true}', "0" * 64, KEY)
    assert finish(db, run) == "passed"
    assert finish(db, run) == "passed"
    with pytest.raises(store.Stale):
        finish(db, run, passed=False)


def test_wrong_firmware_version_fails_the_run(db):
    one(db)
    assert finish(db, store.claim(db, "d0"), sha="fff999") == "failed"
    assert db.execute("SELECT diagnosis FROM runs").fetchone()["diagnosis"]["category"] == "infrastructure"


def test_bench_faults_quarantine_the_device_and_release_needs_a_name(db):
    one(db, points=[("TT", v, 25.0) for v in (0.70, 0.75, 0.80, 0.82)])
    for _ in range(3):
        finish(db, store.claim(db, "d0"), passed=False, log="instrument offline: SCPI timeout")
    assert store.claim(db, "d0") is None
    with pytest.raises(ValueError):
        store.unquarantine(db, "d0", "", "")
    store.unquarantine(db, "d0", "lab lead", "cable replaced")
    assert store.claim(db, "d0")


def test_firmware_failures_do_not_quarantine_the_device(db):
    one(db, points=[("TT", v, 25.0) for v in (0.70, 0.75, 0.80, 0.82)])
    for _ in range(3):
        finish(db, store.claim(db, "d0"), passed=False, log="HardFault at 0x0800")
    assert store.claim(db, "d0")


def test_cancel_frees_the_device_and_refuses_the_result(db):
    one(db)
    run = store.claim(db, "d0")
    store.cancel(db, run["id"])
    with pytest.raises(store.Stale):
        finish(db, run)
    assert db.execute("SELECT state FROM devices").fetchone()["state"] == "available"


def test_gate_promotes_good_build_then_rejects_the_slower_one(db):
    store.add_device(db, "d0", "sim", "TT")
    verdicts = []
    for version, slowdown in (("v1", 0.0), ("v2", 0.06)):
        b = store.add_build(db, version, "abc123", slowdown)
        store.schedule(db, b["id"], version, points=[("TT", 0.75, 25.0)])
        data = pvt.measure("TT", 0.75, 25.0, slowdown)
        finish(db, store.claim(db, "d0"), **data)
        verdicts.append(store.gate(db, version))
    assert [v["verdict"] for v in verdicts] == ["promoted", "rejected"]
    assert verdicts[1]["baseline"] == "v1"
    assert db.execute("SELECT report->>'verdict' AS v FROM gates WHERE batch='v2'").fetchone()["v"] == "rejected"


def test_database_outage_surfaces_as_an_error_not_a_pass(db):
    one(db)
    run = store.claim(db, "d0")
    with store.connect(URL) as other:
        other.close()
        with pytest.raises(Exception):
            finish(other, run)
    assert db.execute("SELECT state FROM runs").fetchone()["state"] == "running"
