"""Run the ``dnpsoup_exec`` binary on validated inputs."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .input import DnpsoupInput
from .results import Result, load_result

EXEC_ENV = "DNPSOUP_EXEC"
EXEC_NAME = "dnpsoup_exec.exe" if os.name == "nt" else "dnpsoup_exec"


class DnpsoupNotFound(FileNotFoundError):
    pass


class DnpsoupRunError(RuntimeError):
    def __init__(self, message: str, log: str, workdir: Path):
        super().__init__(f"{message}\n--- last output ---\n{log[-2000:]}\n(run folder: {workdir})")
        self.log = log
        self.workdir = workdir


# Platform wheels carry the engine release this SDK was tested with here.
BUNDLED_EXEC = Path(__file__).parent / "_engine" / EXEC_NAME


def bundled_executable() -> Path | None:
    """The ``dnpsoup_exec`` shipped in this wheel, if it has one."""
    if not BUNDLED_EXEC.is_file():
        return None
    if not os.access(BUNDLED_EXEC, os.X_OK):
        # Some installers drop the executable bit; the file is ours to fix.
        BUNDLED_EXEC.chmod(BUNDLED_EXEC.stat().st_mode | 0o111)
    return BUNDLED_EXEC


def find_executable(executable: str | os.PathLike[str] | None = None) -> Path:
    """The engine to run: ``executable``, else ``$DNPSOUP_EXEC``, else the one bundled
    with this package, else ``dnpsoup_exec`` on PATH."""
    candidate = (executable or os.environ.get(EXEC_ENV) or bundled_executable()
                 or shutil.which(EXEC_NAME))
    if not candidate:
        raise DnpsoupNotFound(
            f"cannot find {EXEC_NAME}: pass executable=..., set ${EXEC_ENV}, or put it on PATH"
            " (wheels for macOS, Linux x86_64 and Windows x86_64 include it)"
        )
    path = Path(candidate).expanduser()
    if not (path.is_file() and os.access(path, os.X_OK)):
        raise DnpsoupNotFound(f"{path} is not an executable file")
    return path.resolve()


@dataclass
class Run:
    input: DnpsoupInput
    result: Result
    log: str
    workdir: Path


_print_lock = threading.Lock()


def _printer(prefix: str = "") -> Callable[[str], None]:
    """Print engine output lines as they arrive, whole lines at a time."""
    def echo(line: str) -> None:
        with _print_lock:
            print(prefix + line.rstrip("\r\n"), flush=True)
    return echo


def run(
    sim: DnpsoupInput,
    *,
    executable: str | os.PathLike[str] | None = None,
    workdir: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    threads_per_run: int | None = 1,
    quiet: bool = False,
) -> Run:
    """Run a validated input in ``workdir`` (a new temp folder by default).

    The engine's output, including its progress lines, prints as it runs unless
    ``quiet``; either way it is kept in ``Run.log`` and ``dnpsoup.log``. Publish
    ``simulation.result`` after a successful run. Each folder supports one active
    run, and ``timeout`` raises :class:`subprocess.TimeoutExpired`.
    """
    return _run(sim, executable, workdir, timeout, threads_per_run,
                None if quiet else _printer())


def _run(
    sim: DnpsoupInput,
    executable: str | os.PathLike[str] | None,
    workdir: str | os.PathLike[str] | None,
    timeout: float | None,
    threads_per_run: int | None,
    echo: Callable[[str], None] | None,
) -> Run:
    exe = find_executable(executable)
    folder = (Path(workdir).expanduser().resolve() if workdir is not None
              else Path(tempfile.mkdtemp(prefix="dnpsoup-")))
    folder.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    if threads_per_run is not None:
        # BLAS threading on top of the engine's own `ncores` oversubscribes the CPU.
        env.setdefault("OMP_NUM_THREADS", str(threads_per_run))

    lock = folder / ".dnpsoup-running"
    try:
        lock.mkdir()
    except FileExistsError as err:
        raise DnpsoupRunError("run folder is already in use", "", folder) from err
    try:
        return _run_in_folder(sim.validated(), exe, folder, env, timeout, echo)
    finally:
        lock.rmdir()


def _execute(
    args: list[str], folder: Path, env: dict[str, str], timeout: float | None,
    echo: Callable[[str], None] | None,
) -> tuple[int, str]:
    """Run the engine, passing each output line to ``echo`` as it arrives.

    Lines are read in the calling thread, so Jupyter shows them in the running cell.
    Returns the exit code and the whole output (stdout and stderr, in order).
    """
    proc = subprocess.Popen(
        args, cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", bufsize=1,
    )
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout, stop) if timeout is not None else None
    if timer:
        timer.daemon = True
        timer.start()
    lines: list[str] = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line)
            if echo:
                echo(line)
        returncode = proc.wait()
    except BaseException:
        proc.kill()  # e.g. KeyboardInterrupt: don't leave the engine running
        proc.wait()
        raise
    finally:
        if timer:
            timer.cancel()
        proc.stdout.close()
    log = "".join(lines)
    if timed_out.is_set():
        raise subprocess.TimeoutExpired(args, timeout, output=log)
    return returncode, log


def _run_in_folder(
    sim: DnpsoupInput, exe: Path, folder: Path, env: dict[str, str], timeout: float | None,
    echo: Callable[[str], None] | None,
) -> Run:
    input_path = folder / "input.json"
    log_path = folder / "dnpsoup.log"
    sim.save(input_path)
    with tempfile.TemporaryDirectory(prefix=".result-", dir=folder) as output:
        result_path = Path(output) / "simulation.result"
        try:
            returncode, log = _execute(
                [str(exe), str(input_path), str(result_path)], folder, env, timeout, echo)
        except subprocess.TimeoutExpired as err:
            log_path.write_text(err.output or "", encoding="utf-8")
            raise
        log_path.write_text(log, encoding="utf-8")
        if returncode != 0:
            raise DnpsoupRunError(f"{exe.name} exited with code {returncode}", log, folder)
        if not result_path.is_file() or result_path.stat().st_size == 0:
            raise DnpsoupRunError(f"{exe.name} wrote no result", log, folder)
        try:
            result = load_result(result_path)
        except ValueError as err:
            message = f"{exe.name} wrote an invalid result: {err}"
            raise DnpsoupRunError(message, log, folder) from err
        result_path.replace(folder / "simulation.result")
    return Run(input=sim, result=result, log=log, workdir=folder)


def run_many(
    sims: Iterable[DnpsoupInput],
    *,
    max_workers: int | None = None,
    workdir: str | os.PathLike[str] | None = None,
    executable: str | os.PathLike[str] | None = None,
    timeout: float | None = None,
    threads_per_run: int | None = 1,
    quiet: bool = False,
) -> Sequence[Run]:
    """Run several inputs in parallel processes; results keep the input order.

    With ``workdir`` each run gets its own numbered subfolder. Unless ``quiet``, the
    engines' output prints as they run, each line tagged with its run number
    (``[run 3] ...``, counting from 0 like the results).
    """
    sims = list(sims)
    root = Path(workdir) if workdir else None

    def one(i_sim: tuple[int, DnpsoupInput]) -> Run:
        i, sim = i_sim
        wd = root / f"run-{i:04d}" if root else None
        echo = None if quiet else _printer(f"[run {i}] ")
        return _run(sim, executable, wd, timeout, threads_per_run, echo)

    with ThreadPoolExecutor(max_workers=max_workers or os.cpu_count()) as pool:
        return list(pool.map(one, enumerate(sims)))
