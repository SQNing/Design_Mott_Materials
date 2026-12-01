"""Durable supervisor and resource-bounded computation process (Linux)."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback

from research.state import process_identity, read_json, write_json


def failure(inputs, blocker, status="failed"):
    progress = Path(inputs.get("work_directory", "")) / "comparison-progress.json"
    counts = ({"solver_runs": read_json(progress)["solver_runs"] if progress.exists() else 0}
              if inputs["task"] in {"reduction_validation", "mechanism_test"} else {})
    return {"schema_version": "research-result/v1", "result_id": inputs["result_id"],
            "model_id": inputs["model_id"], "task": inputs["task"],
            "execution_status": status, "scientific_status": "inconclusive",
            "code_identity": inputs["code_identity"], "blocker": blocker,
            "finished_at": time.time(), "diagnostics": [], "scientific_scope": [],
            "suggested_actions": [], **counts}


def compute(directory, inputs):
    # Set limits before importing NumPy/SciPy. The stdlib-only supervisor remains
    # alive to record failure even if the numerical process runs out of memory.
    import resource
    memory = int(inputs["max_memory_mb"] * 1024 ** 2)
    memory_enforcement = "RLIMIT_AS"
    try:
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    except (OSError, ValueError) as exc:
        # macOS rejects RLIMIT_AS outright (the kernel does not enforce it).
        # The supervisor still bounds wall time; record the degradation
        # instead of pretending the memory limit is enforced.
        memory_enforcement = "unavailable: " + str(exc)
    origin = time.monotonic()
    origin_wall = time.time()
    execution = read_json(directory / "execution.json")
    startup = max(0., origin_wall - execution["started_at"])
    try:
        from research.contracts import same_code_identity
        if not same_code_identity(inputs["code_identity"]):
            raise RuntimeError("implementation/environment changed before calculation")
        from research.adapters import run_calculation
        result = run_calculation(inputs)
        if not same_code_identity(inputs["code_identity"]):
            raise RuntimeError("implementation/environment changed during calculation")
        result["calculation_fingerprint"] = inputs["calculation_fingerprint"]
        result["finished_at"] = time.time()
    except Exception as exc:
        traceback.print_exc()
        result = failure(inputs, type(exc).__name__ + ": " + str(exc))
    result["memory_limit_enforcement"] = memory_enforcement
    result["compute_seconds"] = startup + time.monotonic() - origin
    write_json(directory / "computation-result.json", result)


def supervise(directory, inputs):
    origin = time.monotonic()
    origin_wall = time.time()
    execution = read_json(directory / "execution.json")
    startup = max(0., origin_wall - execution["started_at"])

    def checkpoint(terminal=False):
        duration = startup + time.monotonic() - origin
        write_json(directory / "timing.json", {
            "result_id": inputs["result_id"], "elapsed_seconds": duration,
            "updated_at": time.time(), "terminal": terminal, "clock": "monotonic",
            "checkpoint_interval_seconds": .25})
        return duration

    checkpoint()
    with (directory / "calculation.log").open("ab") as stream:
        # Normalize the interpreter path (but keep virtualenv symlinks: a
        # realpath would select the base interpreter and lose site-packages)
        # so a relative sys.executable cannot break the child.
        executable = os.path.abspath(sys.executable) if sys.executable else sys.executable
        child = subprocess.Popen([executable, "-B", "-m", "research.worker",
                                  str(directory), "--compute"],
                                 stdin=subprocess.DEVNULL, stdout=stream,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        write_json(directory / "computation.json", {"worker": process_identity(child.pid),
                                                   "started_at": time.time()})
        deadline = (None if inputs["timeout"] is None else
                    origin + max(0., inputs["timeout"] - startup))
        timed_out = False
        while child.poll() is None:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                timed_out = True
                break
            try:
                child.wait(timeout=.25 if remaining is None else min(.25, remaining))
            except subprocess.TimeoutExpired:
                checkpoint()
        if timed_out:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
            result = failure(inputs, "wall-time-limit", "timed_out")
            result["compute_seconds"] = checkpoint(terminal=True)
            write_json(directory / "result.json", result)
            return
    output = directory / "computation-result.json"
    if output.exists():
        result = read_json(output)
    else:
        result = failure(inputs, "computation-exited-without-result (exit %s); inspect calculation.log" % child.returncode)
    result["compute_seconds"] = checkpoint(terminal=True)
    write_json(directory / "result.json", result)


def main():
    directory = Path(sys.argv[1])
    inputs = read_json(directory / "input.json")
    if "--compute" in sys.argv[2:]:
        compute(directory, inputs)
    else:
        try:
            supervise(directory, inputs)
        except Exception as exc:
            traceback.print_exc()
            write_json(directory / "result.json", failure(inputs, "supervisor: " + str(exc)))


if __name__ == "__main__":
    main()
