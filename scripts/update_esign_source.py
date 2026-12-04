#!/usr/bin/env python3
"""Write the eSign source JSON committed at docs/esign.json."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

SOURCE_URL = "https://raw.githubusercontent.com/crazyp83/battle_of_the_bulges/main/docs/esign.json"
ICON_URL = "https://raw.githubusercontent.com/crazyp83/battle_of_the_bulges/main/docs/icon.png"


def build_source(version: str, bundle_id: str, download_url: str, size: int, notes: str) -> dict:
    description = notes.strip() or (
        "Unsigned IPA. In eSign, sign it with your own certificate, then install it."
    )
    return {
        "name": "Battle of the Bulges",
        "identifier": "com.crazyp83.battleofthebulges.source",
        "sourceURL": SOURCE_URL,
        "apps": [
            {
                "name": "Battle of the Bulges",
                "bundleIdentifier": bundle_id,
                "developerName": "EpicLust",
                "subtitle": "Visual novel for iPhone, signed in eSign",
                "version": version,
                "versionDate": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "versionDescription": description,
                "localizedDescription": (
                    "Battle of the Bulges for iPhone. Download the IPA from this source, "
                    "sign it in eSign with your own certificate, and install it. "
                    "The app is landscape and needs iOS 13 or later."
                ),
                "downloadURL": download_url,
                "iconURL": ICON_URL,
                "tintColor": "0099cc",
                "size": size,
            }
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--bundle-id", required=True)
    parser.add_argument("--download-url", required=True)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--output", default="docs/esign.json")
    args = parser.parse_args()

    document = build_source(
        args.version,
        args.bundle_id,
        args.download_url,
        args.size,
        args.notes,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output}")


if __name__ == "__main__":
    main()
