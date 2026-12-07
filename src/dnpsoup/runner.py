"""Run the ``dnpsoup_exec`` binary on validated inputs."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .input import DnpsoupInput
from .results import Result, load_result

EXEC_ENV = "DNPSOUP_EXEC"
EXEC_NAME = "dnpsoup_exec"


class DnpsoupNotFound(FileNotFoundError):
    pass


class DnpsoupRunError(RuntimeError):
    def __init__(self, message: str, log: str, workdir: Path):
        super().__init__(f"{message}\n--- last output ---\n{log[-2000:]}\n(run folder: {workdir})")
        self.log = log
        self.workdir = workdir


def find_executable(executable: str | os.PathLike[str] | None = None) -> Path:
    """Explicit path, else ``$DNPSOUP_EXEC``, else ``dnpsoup_exec`` on PATH."""
    candidate = executable or os.environ.get(EXEC_ENV) or shutil.which(EXEC_NAME)
    if not candidate:
        raise DnpsoupNotFound(
            f"cannot find {EXEC_NAME}: pass executable=..., set ${EXEC_ENV}, or put it on PATH"
        )
    path = Path(candidate).expanduser()
    if not (path.is_file() and os.access(path, os.X_OK)):
        raise DnpsoupNotFound(f"{path} is not an executable file")
    return path


@dataclass
class Run:
    input: DnpsoupInput
    result: Result
    log: str
    workdir: Path


def run(
    sim: DnpsoupInput,
    *,
    executable: str | os.PathLike[str] | None = None,
    workdir: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    threads_per_run: int | None = 1,
) -> Run:
    """Validate ``sim``, write it to ``workdir`` (a new temp folder by default), run the
    engine and parse its result. Raises :class:`DnpsoupRunError` on failure."""
    exe = find_executable(executable)
    sim = sim.validated()
    folder = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="dnpsoup-"))
    folder.mkdir(parents=True, exist_ok=True)
    input_path = folder / "input.json"
    result_path = folder / "simulation.result"
    sim.save(input_path)

    env = dict(os.environ)
    if threads_per_run is not None:
        # BLAS threading on top of the engine's own `ncores` oversubscribes the CPU.
        env.setdefault("OMP_NUM_THREADS", str(threads_per_run))
    proc = subprocess.run(
        [str(exe), str(input_path), str(result_path)],
        cwd=folder, env=env, capture_output=True, text=True, timeout=timeout,
    )
    log = proc.stdout + proc.stderr
    (folder / "dnpsoup.log").write_text(log, encoding="utf-8")
    if proc.returncode != 0:
        raise DnpsoupRunError(f"{exe.name} exited with code {proc.returncode}", log, folder)
    if not result_path.is_file() or result_path.stat().st_size == 0:
        raise DnpsoupRunError(f"{exe.name} wrote no result", log, folder)
    return Run(input=sim, result=load_result(result_path), log=log, workdir=folder)


def run_many(
    sims: Iterable[DnpsoupInput],
    *,
    max_workers: int | None = None,
    workdir: str | os.PathLike[str] | None = None,
    **kwargs,
) -> Sequence[Run]:
    """Run several inputs in parallel processes; results keep the input order.

    With ``workdir`` each run gets its own numbered subfolder.
    """
    sims = list(sims)
    root = Path(workdir) if workdir else None

    def one(i_sim: tuple[int, DnpsoupInput]) -> Run:
        i, sim = i_sim
        wd = root / f"run-{i:04d}" if root else None
        return run(sim, workdir=wd, **kwargs)

    with ThreadPoolExecutor(max_workers=max_workers or os.cpu_count()) as pool:
        return list(pool.map(one, enumerate(sims)))
