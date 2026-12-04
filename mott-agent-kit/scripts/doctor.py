#!/usr/bin/env python3
"""mott-agent-kit environment doctor: one-command capability probe.

Prints a JSON report describing which numerical backends are usable on this
machine (Python stack, spinforge, dft2model, Julia/ITensor, NetKet/JAX, MPI,
DSQSS/DLA, GPU) and what is missing.  Every probe degrades to ``status:
"missing"`` or ``"unknown"`` instead of raising, so the script is safe to run
on a bare machine.

Usage:
    python doctor.py            # human summary + JSON to stdout
    python doctor.py --json     # JSON only
    python doctor.py --deep     # additionally import ITensors and NetKet/JAX (slower)
    python doctor.py --strict   # exit 1 if any required backend is missing
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

REQUIRED = {
    "python": "core package stack",
    "spinforge": "canonical-model solvers",
    "dft2model": "Wannier downfolding",
}


def _kit_root():
    """Return the mott-agent-kit directory (this file lives in <kit>/scripts)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _first_existing(candidates):
    for candidate in candidates:
        if candidate and os.path.isdir(candidate):
            return candidate
    return candidates[0] if candidates else None


def _run(command, timeout=20, cwd=None, env=None):
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=timeout, cwd=cwd, env=env)
        return {"returncode": completed.returncode,
                "stdout": completed.stdout.strip()[-4000:],
                "stderr": completed.stderr.strip()[-2000:]}
    except FileNotFoundError:
        return {"returncode": -1, "stdout": "", "stderr": "command not found"}
    except subprocess.TimeoutExpired:
        return {"returncode": -2, "stdout": "", "stderr": "timeout"}
    except OSError as exc:
        return {"returncode": -3, "stdout": "", "stderr": str(exc)}


def _which(name, env_var=None):
    if env_var and os.environ.get(env_var):
        return os.environ[env_var]
    return shutil.which(name)


def probe_python():
    report = {"status": "ok", "executable": sys.executable,
              "version": sys.version.split()[0]}
    for module in ("numpy", "scipy", "toml"):
        try:
            imported = __import__(module)
            report[module] = getattr(imported, "__version__", "unknown")
        except ImportError:
            report[module] = None
            report["status"] = "degraded"
    return report


def probe_spinforge():
    kit = _kit_root()
    parent = os.path.dirname(kit)
    candidates = [
        os.environ.get("SPINFORGE_SCRIPTS"),
        os.path.join(kit, "translation-invariant-spin-model-simplifier", "scripts"),
        os.path.join(parent, "translation-invariant-spin-model-simplifier", "scripts"),
        os.path.join(parent, "spinforge", "translation-invariant-spin-model-simplifier", "scripts"),
    ]
    scripts = _first_existing(candidates)
    report = {"status": "missing", "scripts": scripts,
              "candidates": [candidate for candidate in candidates if candidate], "modules": {}}
    if not os.path.isdir(scripts):
        report["advice"] = "set SPINFORGE_SCRIPTS to .../spinforge/translation-invariant-spin-model-simplifier/scripts"
        return report
    report["status"] = "ok"
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    for module in ("quantum.retained_ed", "quantum.thermal_driver",
                   "quantum.dsqss_driver", "quantum.sac", "quantum.scattering",
                   "research.adapters"):
        try:
            __import__(module, fromlist=["*"])
            report["modules"][module] = "ok"
        except Exception as exc:  # collection errors must not kill the doctor
            report["modules"][module] = "error: %s" % exc
            report["status"] = "degraded"
    return report


def probe_dft2model():
    kit = _kit_root()
    parent = os.path.dirname(kit)
    candidates = [
        os.environ.get("DFT2MODEL_ROOT"),
        os.path.join(os.path.dirname(parent), "dft2model"),
        os.path.join(parent, "dft2model"),
    ]
    root = _first_existing(candidates)
    report = {"status": "missing", "root": root,
              "candidates": [candidate for candidate in candidates if candidate]}
    if os.path.isdir(root):
        report["status"] = "ok"
        report["examples"] = [name for name in ("srmno3_mott", "atomic_spectrum")
                              if os.path.isdir(os.path.join(root, "examples", name))]
    else:
        report["advice"] = "clone dft2model next to spinforge or set DFT2MODEL_ROOT"
    return report


def probe_julia(deep=False):
    command = _which("julia", "SPINFORGE_JULIA_CMD")
    report = {"status": "missing", "command": command,
              "project": os.environ.get("SPINFORGE_DMRG_PROJECT")}
    if command is None:
        report["advice"] = "install Julia and ITensorMPS, or set SPINFORGE_JULIA_CMD"
        return report
    version = _run([command, "--version"], timeout=20)
    report["version"] = version["stdout"] or version["stderr"]
    report["status"] = "ok" if version["returncode"] == 0 else "unknown"
    if deep and report["status"] == "ok":
        project = report["project"]
        args = [command]
        if project:
            args.append("--project=%s" % project)
        args += ["--startup-file=no", "-e", "using ITensors; println(ITensors.__version__)"]
        probe = _run(args, timeout=180)
        report["itensors"] = probe["stdout"] or probe["stderr"]
        report["itensors_ok"] = probe["returncode"] == 0
    return report


def probe_netket(deep=False):
    python = os.environ.get("SPINFORGE_NETKET_PYTHON")
    report = {"status": "missing", "python": python}
    if not python:
        report["advice"] = "create the NetKet venv and set SPINFORGE_NETKET_PYTHON"
        return report
    if not os.path.isfile(python):
        report["advice"] = "SPINFORGE_NETKET_PYTHON does not point to an existing executable"
        return report
    if not deep:
        version = _run([python, "--version"], timeout=20)
        report["python_version"] = version["stdout"] or version["stderr"]
        report["status"] = "ok" if version["returncode"] == 0 else "unknown"
        report["note"] = "run with --deep to verify netket/jax imports and devices"
        return report
    probe = _run([python, "-c", "import netket, jax; print(netket.__version__); "
                                "print(jax.default_backend()); "
                                "print(jax.devices())"], timeout=180)
    if probe["returncode"] != 0:
        report["stderr"] = probe["stderr"]
        report["advice"] = "install netket and jax in SPINFORGE_NETKET_PYTHON"
        return report
    lines = [line for line in probe["stdout"].splitlines() if line.strip()]
    report.update({"status": "ok", "netket": lines[0] if lines else None,
                   "jax_backend": lines[1] if len(lines) > 1 else None,
                   "devices": lines[2:]})
    return report


def _find_mpirun():
    override = os.environ.get("SPINFORGE_MPIRUN")
    if override:
        return override
    for name in ("mpirun", "mpiexec"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in ("/opt/homebrew/bin/mpirun", "/usr/local/bin/mpirun",
                      "/usr/bin/mpirun", "/opt/homebrew/bin/mpiexec",
                      "/usr/local/bin/mpiexec"):
        if os.path.isfile(candidate):
            return candidate
    return None


def probe_mpi():
    mpirun = _find_mpirun()
    report = {"status": "missing", "mpirun": mpirun}
    if mpirun is None:
        return report
    probe = _run([mpirun, "--version"], timeout=20)
    report["version"] = (probe["stdout"] or probe["stderr"]).splitlines()[0:2]
    report["status"] = "ok" if probe["returncode"] == 0 else "unknown"
    return report


def probe_dsqss():
    root = os.environ.get("SPINFORGE_DSQSS_ROOT")
    report = {"status": "missing", "root": root}
    if root is None:
        report["advice"] = "build DSQSS and set SPINFORGE_DSQSS_ROOT (see docs/superpowers/validation/2026-12-04-phase13-dsqss)"
        return report
    binary = os.path.join(root, "build", "src", "dla", "dla")
    tools = os.path.join(root, "build", "tool", "dla_pre")
    report.update({"binary": binary, "binary_ok": os.path.isfile(binary),
                   "tools_ok": os.path.isfile(tools)})
    report["status"] = "ok" if report["binary_ok"] and report["tools_ok"] else "degraded"
    python = os.environ.get("SPINFORGE_PYTHON") or os.environ.get("PYTHON") or sys.executable
    dependencies = _run([python, "-c", "import numpy, scipy, toml; "
                                      "print(numpy.__version__, scipy.__version__, toml.__version__)"],
                        timeout=60)
    report["preprocess_python"] = {"executable": python,
                                   "ok": dependencies["returncode"] == 0,
                                   "versions": dependencies["stdout"] or dependencies["stderr"]}
    if dependencies["returncode"] != 0:
        report["status"] = "degraded"
        report["advice"] = "set SPINFORGE_PYTHON to a python with numpy/scipy/toml for dla_pre"
    return report


def probe_gpu():
    nvidia = shutil.which("nvidia-smi")
    report = {"status": "missing", "cuda": nvidia is not None}
    if nvidia:
        probe = _run([nvidia, "-L"], timeout=20)
        report["devices"] = probe["stdout"].splitlines()
        report["status"] = "ok" if probe["returncode"] == 0 else "unknown"
    else:
        report["note"] = "no nvidia-smi; JAX/NetKet will report the CPU backend"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="JSON only")
    parser.add_argument("--deep", action="store_true",
                        help="also import ITensors and NetKet/JAX (slower)")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when a required backend is missing")
    args = parser.parse_args()
    started = time.time()
    report = {
        "schema": "mott-agent-kit/doctor/v1",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "host": os.uname().nodename if hasattr(os, "uname") else "unknown",
        "python": probe_python(),
        "spinforge": probe_spinforge(),
        "dft2model": probe_dft2model(),
        "julia": probe_julia(deep=args.deep),
        "netket": probe_netket(deep=args.deep),
        "mpi": probe_mpi(),
        "dsqss": probe_dsqss(),
        "gpu": probe_gpu(),
    }
    report["elapsed_seconds"] = round(time.time() - started, 3)
    missing = [name for name in REQUIRED if report[name]["status"] == "missing"]
    report["required_missing"] = missing
    report["advice"] = ("install or point the environment variables for: " + ", ".join(missing)
                        if missing else "all required backends present")
    if not args.json:
        print("mott-agent-kit doctor")
        for name in ("python", "spinforge", "dft2model", "julia", "netket",
                     "mpi", "dsqss", "gpu"):
            print("  %-12s %s" % (name, report[name]["status"]))
        print("  advice: %s" % report["advice"])
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if args.strict and missing else 0


if __name__ == "__main__":
    sys.exit(main())
