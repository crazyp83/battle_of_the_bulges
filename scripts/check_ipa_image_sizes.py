#!/usr/bin/env python3
"""Fail if an IPA shrunk the full-screen pictures.

Ren'Py draws an image at its pixel size. The main menu and the scene
backgrounds in this game are 1280x720. A packaging step that scales them
down makes the scene float inside the screen. This reads those files back
out of the unsigned IPA and checks the pixels.
"""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path

# gui/main_menu.jpg is loaded by that exact name. The others are full-screen
# scene and snooping art. mompillowidle.png is a full-screen alpha hotspot.
SAMPLES = (
    "gui/main_menu.jpg",
    "images/Snooping/mombedroomsnooping.jpg",
    "images/Snooping/mompillowidle.png",
    "images/Day4/sandybeach02c.jpg",
    "images/Day4/shadyguyground.jpg",
    "images/Day4/gymanna04e.jpg",
)
EXPECTED_SIZE = (1280, 720)
# The main menu file has to stay a jpeg at this path. gui.rpy names it.
MUST_KEEP_NAME = "gui/main_menu.jpg"


def has_alpha(image) -> bool:
    if image.mode in ("RGBA", "LA"):
        return image.getchannel("A").getextrema() != (255, 255)
    if image.mode == "P" and "transparency" in image.info:
        return True
    return False


def open_image(data: bytes):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image.size, has_alpha(image), image.mode


def find_member(names: list[str], relative: str) -> str | None:
    suffix = "/" + relative
    matches = [name for name in names if name.endswith(suffix) or name.endswith(relative)]
    if not matches:
        return None
    matches.sort(key=lambda name: (0 if "/game/" in name else 1, len(name)))
    return matches[0]


def replacement_name(relative: str) -> str | None:
    path = Path(relative)
    if path.suffix.lower() == ".webp":
        return None
    return str(path.with_suffix(".webp")).replace("\\", "/")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ipa", required=True, help="Unsigned IPA to inspect")
    parser.add_argument("--game", default="game", help="Repository game directory")
    args = parser.parse_args()

    ipa_path = Path(args.ipa)
    game = Path(args.game)
    if not ipa_path.is_file():
        print(f"IPA not found: {ipa_path}", file=sys.stderr)
        return 1
    if not game.is_dir():
        print(f"game directory not found: {game}", file=sys.stderr)
        return 1

    try:
        import PIL  # noqa: F401
    except ImportError:
        print("Pillow is not installed", file=sys.stderr)
        return 1

    failures: list[str] = []
    with zipfile.ZipFile(ipa_path) as archive:
        names = archive.namelist()
        for relative in SAMPLES:
            repo_path = game / relative
            if not repo_path.is_file():
                failures.append(f"repository file missing: {relative}")
                continue
            repo_size, repo_alpha, _repo_mode = open_image(repo_path.read_bytes())
            if repo_size != EXPECTED_SIZE:
                failures.append(
                    f"{relative} in the repository is {repo_size[0]}x{repo_size[1]}, "
                    f"expected {EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}"
                )

            member = find_member(names, relative)
            packaged_as = relative
            if member is None and relative != MUST_KEEP_NAME:
                webp = replacement_name(relative)
                if webp is not None:
                    member = find_member(names, webp)
                    packaged_as = webp or relative
            if member is None:
                failures.append(f"IPA is missing {relative}")
                continue
            if relative == MUST_KEEP_NAME and not member.endswith(MUST_KEEP_NAME):
                failures.append(f"IPA moved {MUST_KEEP_NAME} to {member}")
                continue

            ipa_size, ipa_alpha, ipa_mode = open_image(archive.read(member))
            print(
                f"{packaged_as}: IPA {ipa_size[0]}x{ipa_size[1]} "
                f"repo {repo_size[0]}x{repo_size[1]} mode {ipa_mode}"
            )
            if ipa_size != repo_size or ipa_size != EXPECTED_SIZE:
                failures.append(
                    f"{relative} is {ipa_size[0]}x{ipa_size[1]} in the IPA "
                    f"and {repo_size[0]}x{repo_size[1]} in the repository; "
                    f"both must be {EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}"
                )
            if repo_alpha and not ipa_alpha:
                failures.append(f"{relative} lost its alpha channel in the IPA")

    if failures:
        print("full-screen image check failed:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1

    print(f"{len(SAMPLES)} full-screen images are still {EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
