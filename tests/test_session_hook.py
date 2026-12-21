"""``.claude/hooks/session-start.sh``: which Python it builds ``.venv`` from.

The rest of the hook is installing, and what it installs is a rule between it and
``ci.yml`` that ``tests/test_conventions.py`` reads off the source. This is the one
thing in it that decides something, so it is lifted out and run: its functions in
bash, against a PATH of stand-ins that each say which version they are and nothing
else, beside a stand-in ``uvx`` that fetches one or fails. Bash on a POSIX system, because that is the only place the hook runs
-- a web session's Linux container -- and a stand-in is a ``#!/bin/sh`` script.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_HOOK = _ROOT / ".claude" / "hooks" / "session-start.sh"

_BASH = shutil.which("bash")

#: What the function needs from outside bash, which is all a PATH of stand-ins holds
#: besides them -- a real ``/usr/bin`` would bring the machine's own interpreters in.
_TOOLS = ("sort", "head")

needs_posix_bash = pytest.mark.skipif(
    os.name == "nt" or _BASH is None or not all(map(shutil.which, _TOOLS)),
    reason="the session hook runs under bash in a Linux container, and nowhere else",
)


#: The hook's functions this runs, each lifted out whole.
_FUNCTIONS = ("newest_python", "fetch_python", "choose_python")


def hook_functions() -> str:
    """``at_least`` and :data:`_FUNCTIONS`, as the hook defines them."""
    source = _HOOK.read_text(encoding="utf-8")
    compare = re.search(r"^at_least\(\) \{.*\}$", source, re.M)
    lifted = [re.search(rf"^{name}\(\) \{{\n.*?^\}}$", source, re.M | re.S) for name in _FUNCTIONS]
    assert compare and all(lifted), "the session hook no longer defines what this runs"
    return "\n".join([compare.group(0), *(match.group(0) for match in lifted if match)]) + "\n"


def stand_in(path: Path, body: str) -> None:
    """An executable ``#!/bin/sh`` script at ``path`` running ``body``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def run(
    tmp_path: Path, installed: dict[str, str], function: str = "newest_python", want: str = ""
) -> str:
    """What ``function`` answers on a PATH of ``.venv/bin``, ``local`` and ``usr``, in
    that order, holding ``installed`` -- each a path under ``tmp_path`` and the
    ``version releaselevel`` that stand-in prints -- with ``want`` as the pin. Where
    ``installed`` holds a ``local/uvx``, its answer is the body that stand-in runs,
    ``{root}`` standing for ``tmp_path``."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in _TOOLS:
        (tools / tool).symlink_to(shutil.which(tool) or tool)
    for where, answer in installed.items():
        body = answer.replace("{root}", str(tmp_path)) if where.endswith("uvx") else f"echo '{answer}'"
        stand_in(tmp_path / where, body)

    searched = [tmp_path / ".venv" / "bin", tmp_path / "local", tmp_path / "usr", tools]
    script = (
        f"{hook_functions()}say() {{ :; }}\n"
        f"venv={shlex.quote(str(tmp_path / '.venv'))}\nwant_py={shlex.quote(want)}\n{function}\n"
    )
    finished = subprocess.run(
        [_BASH or "bash", "-c", script],
        env={"PATH": os.pathsep.join(map(str, searched))},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return finished.stdout.strip().replace(f"{tmp_path}/", "")


@needs_posix_bash
@pytest.mark.parametrize(
    ("installed", "chosen"),
    [
        pytest.param(
            {
                "usr/python3": "3.11.15 final",
                "usr/python3.11": "3.11.15 final",
                "usr/python3.12": "3.12.3 final",
                "usr/python3.13": "3.13.12 final",
                # Not an interpreter, whatever it prints.
                "usr/python3.13-config": "9.9.9 final",
            },
            "usr/python3.13 3.13.12",
            id="the image as it ships, python3 naming the oldest",
        ),
        pytest.param(
            {"usr/python3.13": "3.13.12 final", "local/python3.99": "3.99.0 candidate"},
            "usr/python3.13 3.13.12",
            id="a final release over a newer release candidate",
        ),
        pytest.param(
            {"local/python3.99": "3.99.0 candidate"},
            "local/python3.99 3.99.0",
            id="a release candidate where there is nothing else",
        ),
        pytest.param(
            {
                ".venv/bin/python3": "3.13.12 final",
                ".venv/bin/python3.99": "3.99.0 final",
                "usr/python3.13": "3.13.12 final",
            },
            "usr/python3.13 3.13.12",
            id="never the venv's own, first on PATH or newest",
        ),
        pytest.param(
            {"local/python3.13": "3.13.12 final", "usr/python3.13": "3.13.12 final"},
            "local/python3.13 3.13.12",
            id="the earlier on PATH between two of one version",
        ),
        pytest.param({}, "", id="nothing at all"),
    ],
)
def test_the_venv_is_built_from_the_newest_python_on_path(
    tmp_path: Path, installed: dict[str, str], chosen: str
) -> None:
    """``python3`` is 3.11 on the images a web session starts in, with a 3.12 and a 3.13
    beside it, and 3.11 cannot parse the suite: a hook that took ``python3`` built a
    venv no test could be collected in."""
    assert run(tmp_path, installed) == chosen


#: A ``uvx`` whose ``python install`` succeeds and whose ``python find`` names
#: ``fetched/python3.15``; the test puts that interpreter there itself, outside PATH.
_FETCHES = 'case "$*" in *" python find "*) echo "{root}/fetched/python3.15" ;; esac'

#: What uv fetched, in a directory nothing on PATH reaches.
_FETCHED = {"fetched/python3.15": "3.15.3 final"}

#: A ``uvx`` that cannot fetch: offline, or no such release.
_FAILS = "exit 1"


@needs_posix_bash
@pytest.mark.parametrize(
    ("installed", "want", "chosen"),
    [
        pytest.param(
            {"usr/python3.13": "3.13.12 final", "local/uvx": _FETCHES, **_FETCHED},
            "3.15",
            "fetched/python3.15 3.15.3",
            id="the pin fetched where PATH has only older",
        ),
        pytest.param(
            {"local/uvx": _FETCHES, **_FETCHED},
            "3.15",
            "fetched/python3.15 3.15.3",
            id="the pin fetched where PATH has none",
        ),
        pytest.param(
            {"usr/python3.15": "3.15.1 final", "local/uvx": _FETCHES, **_FETCHED},
            "3.15",
            "usr/python3.15 3.15.1",
            id="nothing fetched where PATH meets the pin",
        ),
        pytest.param(
            {"usr/python3.13": "3.13.12 final", "local/uvx": _FAILS},
            "3.15",
            "usr/python3.13 3.13.12",
            id="the newest on PATH where uv cannot fetch",
        ),
        pytest.param(
            {"usr/python3.13": "3.13.12 final"},
            "3.15",
            "usr/python3.13 3.13.12",
            id="the newest on PATH where there is no uv",
        ),
        pytest.param(
            {"usr/python3.13": "3.13.12 final", "local/uvx": _FETCHES, **_FETCHED},
            "",
            "usr/python3.13 3.13.12",
            id="nothing fetched where nothing is pinned",
        ),
    ],
)
def test_a_python_under_the_pin_is_replaced_by_the_one_uv_fetches(
    tmp_path: Path, installed: dict[str, str], want: str, chosen: str
) -> None:
    """The images a web session starts in carry no Python as new as the pin, and a venv
    built from an older one runs the suite on an interpreter no CI job does."""
    assert run(tmp_path, installed, "choose_python", want) == chosen
