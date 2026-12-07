"""Download the pinned DNPSOUP engine bundle into src/dnpsoup/_engine for a wheel.

    python scripts/fetch_engine.py macos-arm64      # or macos-x86_64, linux-x86_64,
                                                    # windows-x86_64
    python scripts/fetch_engine.py --sums           # print the release's SHA256SUMS

The version and each bundle's SHA-256 are pinned in pyproject.toml under
[tool.dnpsoup.engine]; a download that does not match is refused. Build the wheel
with DNPSOUP_WHEEL_PLATFORM set to the same platform (see hatch_build.py).
"""

from __future__ import annotations

import hashlib
import io
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]
ENGINE_DIR = ROOT / "src" / "dnpsoup" / "_engine"
RELEASES = "https://github.com/cyang019/dnpsoup/releases/download"


def pin() -> dict:
    with open(ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)["tool"]["dnpsoup"]["engine"]


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def fetch(platform: str) -> Path:
    engine = pin()
    version, sums = engine["version"], engine["sha256"]
    if platform not in sums:
        sys.exit(f"no pinned bundle for {platform!r}; pinned: {', '.join(sums)}")
    name = f"dnpsoup-{version}-{platform}"
    windows = platform.startswith("windows")
    archive_name = f"{name}.zip" if windows else f"{name}.tar.gz"
    data = download(f"{RELEASES}/v{version}/{archive_name}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != sums[platform]:
        sys.exit(f"{archive_name} has SHA-256 {digest}, pinned {sums[platform]}")
    shutil.rmtree(ENGINE_DIR, ignore_errors=True)
    staging = ENGINE_DIR.with_name("_engine_download")
    shutil.rmtree(staging, ignore_errors=True)
    if windows:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.namelist():
                # extract only plain paths inside the bundle folder
                if member.startswith(("/", "\\")) or ".." in Path(member).parts:
                    sys.exit(f"{archive_name} has an unsafe path: {member}")
            archive.extractall(staging)
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(staging, filter="data")
    (staging / name).rename(ENGINE_DIR)
    staging.rmdir()
    exe = ENGINE_DIR / ("dnpsoup_exec.exe" if windows else "dnpsoup_exec")
    if not exe.is_file():
        sys.exit(f"{archive_name} has no {name}/{exe.name}")
    (ENGINE_DIR / "VERSION").write_text(f"{version} {platform}\n")
    return exe


def main(argv: list[str]) -> None:
    if argv == ["--sums"]:
        version = pin()["version"]
        print(download(f"{RELEASES}/v{version}/SHA256SUMS").decode(), end="")
    elif len(argv) == 1:
        print(fetch(argv[0]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
