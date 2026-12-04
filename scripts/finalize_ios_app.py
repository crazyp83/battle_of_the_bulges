#!/usr/bin/env python3
"""Fill in the Info.plist keys eSign and zsign expect on an unsigned iOS app."""

from __future__ import annotations

import argparse
import plistlib
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, help="Path to the .app bundle")
    parser.add_argument("--bundle-id", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--short-version", required=True)
    parser.add_argument("--build-version", required=True)
    args = parser.parse_args()

    app = Path(args.app)
    plist_path = app / "Info.plist"
    if not plist_path.is_file():
        print(f"Info.plist not found at {plist_path}", file=sys.stderr)
        return 1

    with plist_path.open("rb") as handle:
        info = plistlib.load(handle)

    info["CFBundleIdentifier"] = args.bundle_id
    info["CFBundleDisplayName"] = args.display_name
    info["CFBundleName"] = args.display_name
    info["CFBundleShortVersionString"] = args.short_version
    info["CFBundleVersion"] = str(args.build_version)
    info["CFBundlePackageType"] = "APPL"
    info["LSRequiresIPhoneOS"] = True
    info["ITSAppUsesNonExemptEncryption"] = False
    info["CFBundleSupportedPlatforms"] = ["iPhoneOS"]
    if not info.get("MinimumOSVersion"):
        info["MinimumOSVersion"] = "13.0"

    executable = info.get("CFBundleExecutable")
    if not executable or not isinstance(executable, str):
        print("CFBundleExecutable is missing", file=sys.stderr)
        return 1
    executable_path = app / executable
    if not executable_path.is_file():
        print(f"CFBundleExecutable does not exist: {executable_path}", file=sys.stderr)
        return 1

    # XML keeps the plist easy to inspect and is what zsign already accepts.
    with plist_path.open("wb") as handle:
        plistlib.dump(info, handle, fmt=plistlib.FMT_XML)

    pkginfo = app / "PkgInfo"
    if not pkginfo.exists():
        pkginfo.write_bytes(b"APPL????")

    print(
        f"Info.plist bundle {info['CFBundleIdentifier']} "
        f"version {info['CFBundleShortVersionString']} ({info['CFBundleVersion']}) "
        f"executable {executable} minimum iOS {info['MinimumOSVersion']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
