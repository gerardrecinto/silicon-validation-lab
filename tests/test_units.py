import json
import pathlib

import pytest

from agent import agent
from lab import instruments, pvt
from lab.diagnose import diagnose

CASES = json.loads((pathlib.Path(__file__).parent / "diagnosis_cases.json").read_text())


def test_matrix_and_model_are_repeatable():
    assert len(pvt.matrix()) == 27
    assert pvt.measure("SS", 0.7, 105, seed=1) == pvt.measure("SS", 0.7, 105, seed=1)


def test_slow_hot_low_voltage_has_less_margin():
    assert pvt.measure("SS", 0.70, 105)["timing_margin"] < pvt.measure("FF", 0.80, -20)["timing_margin"]


def test_statistics():
    s = pvt.summary([1, 2, 3, 4, 5])
    assert s["mean"] == 3 and s["p50"] == 3 and round(s["stdev"], 3) == 1.581
    assert pvt.outliers([10, 10.1, 9.9, 10, 25]) == [4]
    assert not pvt.regressed([10, 10.1, 9.9] * 10, [10.1, 10.2, 10.0] * 10)
    assert pvt.regressed([10, 10.1, 9.9] * 10, [11, 11.1, 10.9] * 10)


def test_simulated_bench_limits_and_interlock():
    server, bench = instruments.serve()
    c = instruments.Client("127.0.0.1", server.server_address[1])
    try:
        c.set_point(0.75, 25)
        assert c.ask("MEAS:VOLT?") == "0.750"
        with pytest.raises(ValueError):
            c.set_point(1.2, 25)
        with pytest.raises(RuntimeError):
            c.ask("VOLT 3.3")
        bench.interlock_open = True
        with pytest.raises(RuntimeError, match="interlock"):
            c.set_point(0.75, 25)
    finally:
        c.close()
        server.shutdown()
        server.server_close()


def test_client_refuses_real_hardware_by_default(monkeypatch):
    monkeypatch.delenv("LAB_ALLOW_HARDWARE", raising=False)
    with pytest.raises(PermissionError):
        instruments.Client("192.0.2.10", 5025)


def test_missing_firmware_image_fails_with_a_reason():
    r = agent.run_qemu({}, "/nope.elf")
    assert not r["passed"] and "artifact not found" in r["log"]


@pytest.mark.parametrize("case", CASES["rule_cases"], ids=lambda c: c["log"][:30])
def test_labeled_failures(case):
    d = diagnose(case["log"])
    assert d["category"] == case["label"]
    assert d["verified"] is False and (d["evidence"] or d["category"] == "unknown")
