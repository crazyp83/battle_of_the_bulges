#!/usr/bin/env python3
"""Shrink images in a Ren'Py game directory so an iOS IPA can fit GitHub Releases.

GitHub Release assets must be under 2 GiB. This script edits files in place.
Run it on the CI checkout, not on a tree you want to commit.

Battle of the Bulges is about 1.0 GiB, so the default run leaves every picture
alone. Scaling starts only when the game directory is over the packaging budget.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
# Leave headroom for the iOS runtime (executable, MetalANGLE, Python library)
# under GitHub's 2 GiB release-asset limit.
DEFAULT_GAME_BUDGET = int(1.75 * 1024 * 1024 * 1024)


def directory_size(root: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def has_alpha(image) -> bool:
    if image.mode in ("RGBA", "LA"):
        return image.getchannel("A").getextrema() != (255, 255)
    if image.mode == "P" and "transparency" in image.info:
        return True
    return False


def resize_image(image, max_edge: int):
    from PIL import Image

    width, height = image.size
    longest = max(width, height)
    if longest <= max_edge:
        return image
    scale = max_edge / float(longest)
    size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    return image.resize(size, resampling)


def quantize_png(path: Path) -> None:
    fd, raw_tmp = tempfile.mkstemp(prefix=".pngquant-", suffix=".png", dir=path.parent)
    os.close(fd)
    tmp = Path(raw_tmp)
    try:
        result = subprocess.run(
            [
                "pngquant",
                "--quality=65-95",
                "--speed",
                "4",
                "--force",
                "--skip-if-larger",
                "--output",
                str(tmp),
                str(path),
            ],
            check=False,
        )
        if result.returncode == 0 and tmp.is_file() and tmp.stat().st_size < path.stat().st_size:
            os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def process_file(path: Path, max_edge: int, jpeg_quality: int) -> bool:
    """Return True when the file was rewritten."""
    from PIL import Image

    suffix = path.suffix.lower()
    with Image.open(path) as image:
        image.load()
        width, height = image.size
        if max(width, height) <= max_edge:
            return False
        alpha = suffix == ".png" and has_alpha(image)
        if alpha:
            working = image.convert("RGBA")
        else:
            working = image.convert("RGB")
        working = resize_image(working, max_edge)
        working.load()

    tmp = path.with_name(path.name + ".ios-tmp")
    try:
        if suffix == ".png":
            working.save(tmp, format="PNG", optimize=True)
        else:
            working.save(tmp, format="JPEG", quality=jpeg_quality, optimize=True)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()

    if suffix == ".png":
        quantize_png(path)
    return True


def process_tree(game: Path, max_edge: int, jpeg_quality: int) -> tuple[int, int]:
    changed = 0
    seen = 0
    for dirpath, dirnames, filenames in os.walk(game):
        # Ren'Py rebuilds this cache. Skipping it keeps the walk smaller.
        dirnames[:] = [name for name in dirnames if name != "cache"]
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            seen += 1
            try:
                if process_file(path, max_edge, jpeg_quality):
                    changed += 1
            except Exception as exc:  # noqa: BLE001 - one bad picture should not hide which file failed
                raise RuntimeError(f"failed to process {path}: {exc}") from exc
            if seen % 250 == 0:
                print(f"  scanned {seen} images, rewrote {changed}", flush=True)
    return seen, changed


def edge_plan(max_edge: int, floor: int) -> list[int]:
    edges = [max_edge]
    for candidate in (1024, 896):
        if candidate < max_edge and candidate >= floor and candidate not in edges:
            edges.append(candidate)
    return edges


def shutil_which(name: str) -> str | None:
    from shutil import which

    return which(name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", default="game", help="Path to the Ren'Py game directory")
    parser.add_argument("--max-edge", type=int, default=1152, help="Longest side, in pixels")
    parser.add_argument("--min-edge", type=int, default=896, help="Smallest longest-side to try")
    parser.add_argument("--jpeg-quality", type=int, default=82)
    parser.add_argument(
        "--budget-bytes",
        type=int,
        default=DEFAULT_GAME_BUDGET,
        help="Leave pictures alone once the game directory is at or under this size",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print SHRINK=yes or SHRINK=no and do not edit files",
    )
    args = parser.parse_args()

    game = Path(args.game).resolve()
    if not game.is_dir():
        print(f"game directory not found: {game}", file=sys.stderr)
        return 1

    before = directory_size(game)
    print(f"game directory starts at {before / 1024 / 1024:.1f} MiB")

    if before <= args.budget_bytes:
        print(
            f"game directory is inside the {args.budget_bytes / 1024 / 1024:.0f} MiB "
            "packaging budget; pictures are unchanged"
        )
        if args.check:
            print("SHRINK=no")
        return 0

    if args.check:
        print("SHRINK=yes")
        return 0

    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None

    if shutil_which("pngquant") is None:
        print("pngquant is not installed", file=sys.stderr)
        return 1

    for index, edge in enumerate(edge_plan(args.max_edge, args.min_edge)):
        print(f"scaling images whose longest side is over {edge}px")
        seen, changed = process_tree(game, edge, args.jpeg_quality)
        after = directory_size(game)
        print(
            f"edge {edge}: scanned {seen}, rewrote {changed}, "
            f"game directory is {after / 1024 / 1024:.1f} MiB"
        )
        if after <= args.budget_bytes:
            print("game directory is inside the packaging budget")
            return 0
        if index == len(edge_plan(args.max_edge, args.min_edge)) - 1:
            print(
                "game directory is still over the budget. "
                "The IPA step will refuse to upload a file GitHub cannot store.",
                file=sys.stderr,
            )
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
