#!/usr/bin/env python3
"""Keep iOS pictures at their repository pixel size.

GitHub Release assets must be under 2 GiB. This script edits files in place.
Run it on the CI checkout, not on a tree you want to commit.

Battle of the Bulges is about 1.0 GiB, so the default run leaves every picture
alone. This script never resizes. Scaling full-screen art below 1280x720 is
what made scenes in the other games draw small, because Ren'Py displays an
image at its pixel size unless the file is oversampled. If the game directory
is over the packaging budget, pictures that the scripts do not name by
filename are recompressed to lossy WebP at the same width and height. If that
still does not fit, the script fails instead of scaling anything down.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
# Leave headroom for the iOS runtime (executable, MetalANGLE, Python library)
# under GitHub's 2 GiB release-asset limit.
DEFAULT_GAME_BUDGET = int(1.75 * 1024 * 1024 * 1024)
QUOTED_IMAGE = re.compile(
    r"""(?P<quote>['"])(?P<path>[^'"]+\.(?:png|jpe?g|webp))(?P=quote)""",
    re.IGNORECASE,
)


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


def referenced_image_paths(game: Path) -> set[str]:
    """Paths quoted in scripts, relative to the game directory when they are."""
    found: set[str] = set()
    for path in game.rglob("*"):
        if path.suffix.lower() not in {".rpy", ".rpym"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in QUOTED_IMAGE.finditer(text):
            found.add(match.group("path").replace("\\", "/").lstrip("./"))
    return found


def is_path_referenced(relative: str, referenced: set[str]) -> bool:
    """True when a script asks for this file by name, including via images/."""
    relative = relative.replace("\\", "/")
    if relative in referenced:
        return True
    if relative.startswith("images/") and relative[len("images/") :] in referenced:
        return True
    return False


def load_working(path: Path):
    from PIL import Image

    with Image.open(path) as image:
        image.load()
        size = image.size
        alpha = has_alpha(image)
        if alpha:
            working = image.convert("RGBA")
        elif image.mode == "P":
            working = image.convert("RGBA" if "transparency" in image.info else "RGB")
        elif image.mode not in ("RGB", "L", "RGBA", "LA"):
            working = image.convert("RGB")
        else:
            working = image.copy()
    return working, size, alpha


def assert_same_size(path: Path, size: tuple[int, int], alpha: bool) -> None:
    from PIL import Image

    with Image.open(path) as image:
        image.load()
        if image.size != size:
            raise RuntimeError(
                f"{path} changed from {size[0]}x{size[1]} to {image.size[0]}x{image.size[1]}. "
                "Refusing to keep a resized picture."
            )
        if alpha and not has_alpha(image) and image.mode not in ("RGBA", "LA"):
            raise RuntimeError(f"{path} lost its alpha channel")


def recompress_to_webp(path: Path, quality: int) -> bool:
    """Write a same-size lossy WebP. Return True when the file was replaced.

    The original is removed only when the WebP is smaller. Pixel size is
    checked before the original is deleted.
    """
    working, size, alpha = load_working(path)
    dest = path.with_suffix(".webp")
    if dest != path and dest.exists():
        return False

    fd, raw_tmp = tempfile.mkstemp(prefix=".webp-", suffix=".webp", dir=path.parent)
    os.close(fd)
    tmp = Path(raw_tmp)
    try:
        working.save(tmp, format="WEBP", quality=quality, method=4)
        assert_same_size(tmp, size, alpha)
        if tmp.stat().st_size >= path.stat().st_size:
            return False
        os.replace(tmp, dest)
        if dest != path and path.exists():
            path.unlink()
        return True
    finally:
        if tmp.exists():
            tmp.unlink()


def recompress_tree(game: Path, quality: int) -> tuple[int, int, int]:
    referenced = referenced_image_paths(game)
    stems: dict[str, int] = {}
    images: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(game):
        dirnames[:] = [name for name in dirnames if name != "cache"]
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix.lower() not in IMAGE_SUFFIXES:
                continue
            images.append(path)
            key = str(path.with_suffix("").relative_to(game)).replace("\\", "/")
            stems[key] = stems.get(key, 0) + 1

    seen = 0
    changed = 0
    skipped = 0
    for path in images:
        seen += 1
        relative = str(path.relative_to(game)).replace("\\", "/")
        stem = str(path.with_suffix("").relative_to(game)).replace("\\", "/")
        # gui/main_menu.jpg is named by the IPA check and by gui.rpy.
        # Any quoted path has to keep its extension or the script cannot find it.
        # Two files that share a stem would define one image name twice as WebP.
        if (
            relative == "gui/main_menu.jpg"
            or is_path_referenced(relative, referenced)
            or stems.get(stem, 0) > 1
        ):
            skipped += 1
        else:
            try:
                if recompress_to_webp(path, quality):
                    changed += 1
            except Exception as exc:  # noqa: BLE001 - name the picture that failed
                raise RuntimeError(f"failed to recompress {path}: {exc}") from exc
        if seen % 250 == 0:
            print(f"  scanned {seen} images, recompressed {changed}", flush=True)
    return seen, changed, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", default="game", help="Path to the Ren'Py game directory")
    parser.add_argument(
        "--max-edge",
        type=int,
        default=1152,
        help="Accepted for compatibility with the old scaler. Ignored: pictures are never resized.",
    )
    parser.add_argument(
        "--min-edge",
        type=int,
        default=896,
        help="Accepted for compatibility with the old scaler. Ignored: pictures are never resized.",
    )
    parser.add_argument("--jpeg-quality", type=int, default=82, help="Lossy WebP quality, 1-100")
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

    if not 1 <= args.jpeg_quality <= 100:
        print("jpeg-quality must be from 1 to 100", file=sys.stderr)
        return 1

    game = Path(args.game).resolve()
    if not game.is_dir():
        print(f"game directory not found: {game}", file=sys.stderr)
        return 1

    before = directory_size(game)
    print(f"game directory starts at {before / 1024 / 1024:.1f} MiB", flush=True)

    if before <= args.budget_bytes:
        print(
            f"game directory is inside the {args.budget_bytes / 1024 / 1024:.0f} MiB "
            "packaging budget; pictures are unchanged",
            flush=True,
        )
        if args.check:
            print("SHRINK=no")
        return 0

    print(
        "game directory is over the packaging budget. "
        f"max-edge {args.max_edge} and min-edge {args.min_edge} are ignored. "
        "Pictures will be recompressed to lossy WebP at the same pixel size, never resized.",
        flush=True,
    )
    if args.check:
        print("SHRINK=yes")
        return 0

    try:
        from PIL import Image
    except ImportError:
        print("Pillow is not installed", file=sys.stderr)
        return 1

    Image.MAX_IMAGE_PIXELS = None

    seen, changed, skipped = recompress_tree(game, args.jpeg_quality)
    after = directory_size(game)
    print(
        f"recompressed {changed} of {seen} images "
        f"({skipped} left untouched because a script names them or they share a stem). "
        f"game directory is {after / 1024 / 1024:.1f} MiB",
        flush=True,
    )
    if after <= args.budget_bytes:
        print("game directory is inside the packaging budget")
        return 0

    print(
        f"game directory is still {after / 1024 / 1024:.1f} MiB, over the "
        f"{args.budget_bytes / 1024 / 1024:.0f} MiB budget. "
        "Refusing to resize pictures. Full-screen art has to stay at its "
        "repository pixel size, which is 1280x720 for the main menu and the "
        "scene backgrounds. Shrink something else, or the IPA will not fit "
        "GitHub's 2 GiB release limit.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
