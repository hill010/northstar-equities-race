#!/usr/bin/env python3
"""Sandbox entrypoint.

The make.fun sandbox runs this file offline with no environment secrets. Its
only job is to copy the bind receipt PREDICTED.json (next to this file, or in
the working directory) to /output/PREDICTED.json when present.

The actual trading bot is bot.py; it runs outside the sandbox on the
entrant's own machine. Nothing here places orders or reads any credential.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def find_receipt() -> Path | None:
    candidates = [
        Path(__file__).resolve().parent / "PREDICTED.json",
        Path.cwd() / "PREDICTED.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def main() -> int:
    receipt = find_receipt()
    if receipt is None:
        print("PREDICTED.json not found; nothing to copy.")
        return 0

    output_dir = Path("/output")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        destination = output_dir / "PREDICTED.json"
        shutil.copyfile(receipt, destination)
    except OSError as exc:
        # Outside the sandbox /output may not be writable; that is not an
        # error for a local smoke test, so report and exit cleanly.
        print(f"could not copy {receipt} to /output/PREDICTED.json: {exc}")
        return 0

    print(f"copied {receipt} -> {destination} ({destination.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
