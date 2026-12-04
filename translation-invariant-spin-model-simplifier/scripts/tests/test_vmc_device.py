"""GPU trigger interface for the VMC driver (Phase 12)."""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCRIPTS))

import quantum.vmc_driver as driver


class _Completed:
    def __init__(self, stdout, returncode=0):
        self.stdout = stdout
        self.returncode = returncode


def test_device_values_are_validated():
    assert driver._vmc_device({}) == "auto"
    assert driver._vmc_device({"vmc_device": "cpu"}) == "cpu"
    assert driver._vmc_device({"vmc_device": "gpu"}) == "gpu"
    with pytest.raises(ValueError):
        driver._vmc_device({"vmc_device": "tpu"})


def test_gpu_probe_reads_the_jax_platforms(monkeypatch):
    monkeypatch.setattr(driver.subprocess, "run", lambda *a, **k: _Completed("cpu\n"))
    assert driver._gpu_available("/usr/bin/python") is False
    monkeypatch.setattr(driver.subprocess, "run", lambda *a, **k: _Completed("cpu,gpu\n"))
    assert driver._gpu_available("/usr/bin/python") is True
    monkeypatch.setattr(driver.subprocess, "run", lambda *a, **k: _Completed("", 1))
    assert driver._gpu_available("/usr/bin/python") is False


def test_require_gpu_refuses_on_a_cpu_host(monkeypatch):
    monkeypatch.setattr(driver, "_probe_netket", lambda: ("/usr/bin/python", True, {}))
    monkeypatch.setattr(driver, "_gpu_available", lambda path: False)
    result = driver.solve_quantum_vmc({"schema_version": "canonical-hamiltonian/v1"},
                                      {"require_gpu": True})
    assert result["status"] == "gpu-unavailable"
    assert "GPU" in result["blocker"]


def test_requested_device_is_forwarded_to_the_worker_payload(monkeypatch):
    monkeypatch.setattr(driver, "_probe_netket", lambda: ("/usr/bin/python", True, {}))
    captured = {}

    def fake_compile(system, request):
        captured["spec"] = {"site_count": 4, "format": "spinforge-local-operators/v1"}
        return captured["spec"]

    monkeypatch.setattr(driver, "compile_retained_vmc", fake_compile)

    def fake_run(*args, **kwargs):
        raise driver.subprocess.TimeoutExpired(cmd="fake", timeout=1)

    monkeypatch.setattr(driver.subprocess, "run", fake_run)
    result = driver.solve_quantum_vmc({"schema_version": "canonical-hamiltonian/v1"},
                                      {"vmc_device": "cpu", "vmc_timeout_seconds": 1})
    assert captured["spec"]["parameters"]["device"] == "cpu"
    assert result["status"] == "inconclusive"
