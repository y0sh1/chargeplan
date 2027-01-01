"""Fail when integration coverage is not above the Silver threshold."""

from __future__ import annotations

import json
import sys
from pathlib import Path

THRESHOLD = 95.0


def main() -> int:
    report = Path(sys.argv[1] if len(sys.argv) > 1 else "coverage.json")
    data = json.loads(report.read_text(encoding="utf-8"))
    failures: list[str] = []
    total = float(data["totals"]["percent_covered"])
    if total <= THRESHOLD:
        failures.append(f"total coverage {total:.2f}% is not above {THRESHOLD:.0f}%")
    for path, info in sorted(data["files"].items()):
        percent = float(info["summary"]["percent_covered"])
        if percent <= THRESHOLD:
            failures.append(f"{path} coverage {percent:.2f}% is not above {THRESHOLD:.0f}%")
    if failures:
        print("\n".join(failures))
        return 1
    print(f"coverage {total:.2f}% and every module above {THRESHOLD:.0f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
