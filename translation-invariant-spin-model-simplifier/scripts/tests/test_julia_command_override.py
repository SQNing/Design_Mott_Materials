"""Regression for the SPINFORGE_JULIA_CMD override semantics.

A wrapper *script* (shebang) selects its own project, so it must be used
verbatim; a bare interpreter path must still receive the DMRG project and the
no-precompile flags, otherwise the caller silently loses the environment.
"""

import os
import stat

from quantum.dmrg_driver import _DMRG_ENV, _julia_command


def _write(tmp_path, name, body, executable=True):
    path = tmp_path / name
    path.write_text(body)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_bare_interpreter_override_keeps_the_project(tmp_path, monkeypatch):
    interpreter = _write(tmp_path, "julia-bare", "")
    monkeypatch.setenv("SPINFORGE_JULIA_CMD", interpreter)
    monkeypatch.delenv("DESIGN_MOTT_JULIA_CMD", raising=False)
    prefix, _env, _available, _detail = _julia_command()
    assert prefix[0] == interpreter
    assert "--project=%s" % _DMRG_ENV in prefix
    assert "--compiled-modules=no" in prefix


def test_wrapper_script_override_is_used_verbatim(tmp_path, monkeypatch):
    wrapper = _write(tmp_path, "julia-wrapper.sh", "#!/bin/sh\nexec julia \"$@\"\n")
    monkeypatch.setenv("SPINFORGE_JULIA_CMD", wrapper)
    monkeypatch.delenv("DESIGN_MOTT_JULIA_CMD", raising=False)
    prefix, _env, _available, _detail = _julia_command()
    assert prefix == [wrapper]
