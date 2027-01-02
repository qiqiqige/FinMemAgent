"""Rollback a local release pointer. Dry-run is the default."""
from __future__ import annotations

import argparse
import json

from backend.app.release.rollback import ReleasePointerManager


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="runtime/releases")
    parser.add_argument("--target-release-id", default=None)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    manager = ReleasePointerManager(args.root)
    result = manager.rollback(args.target_release_id, dry_run=not args.execute)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
