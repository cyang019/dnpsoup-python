"""Wheel build hook: a platform wheel carries the engine fetched by
scripts/fetch_engine.py; without DNPSOUP_WHEEL_PLATFORM the wheel is pure Python."""

from __future__ import annotations

import os
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

# Bundle platform -> wheel platform tag. The bundles target macOS 12, glibc 2.28 and
# 64-bit Windows 10.
WHEEL_TAGS = {
    "macos-arm64": "macosx_12_0_arm64",
    "macos-x86_64": "macosx_12_0_x86_64",
    "linux-x86_64": "manylinux_2_28_x86_64",
    "windows-x86_64": "win_amd64",
}


class EngineBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        if self.target_name != "wheel":
            return
        engine = Path(self.root) / "src" / "dnpsoup" / "_engine"
        platform = os.environ.get("DNPSOUP_WHEEL_PLATFORM")
        if not platform:
            if engine.exists():
                raise RuntimeError(
                    f"{engine} exists but DNPSOUP_WHEEL_PLATFORM is not set; set it to the"
                    " bundle's platform, or delete the folder for a pure-Python wheel")
            return
        if platform not in WHEEL_TAGS:
            raise RuntimeError(
                f"DNPSOUP_WHEEL_PLATFORM={platform!r}; expected one of {list(WHEEL_TAGS)}")
        stamp = engine / "VERSION"
        if not stamp.is_file() or stamp.read_text().split()[1:] != [platform]:
            raise RuntimeError(f"run `python scripts/fetch_engine.py {platform}` first")
        build_data["pure_python"] = False
        build_data["tag"] = f"py3-none-{WHEEL_TAGS[platform]}"
        # _engine is git-ignored; include it explicitly.
        build_data["artifacts"].append("src/dnpsoup/_engine/**")
