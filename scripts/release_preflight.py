"""Validate a release manifest without contacting external systems by default."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def validate_image_ref(image_ref: str) -> tuple[bool, str]:
    value = str(image_ref or "").strip()
    if not value:
        return False, "image_ref_missing"
    if value.endswith(":latest") or value == "latest":
        return False, "mutable_image_tag_rejected"
    if "@sha256:" in value:
        return True, "digest"
    if re.search(r":v?\d[\w.-]*$", value):
        return True, "immutable_tag"
    return False, "immutable_image_ref_required"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-ref", required=True)
    parser.add_argument("--environment", default="staging")
    parser.add_argument("--dry-run", action="store_true", default=True)
    args = parser.parse_args()
    valid, reason = validate_image_ref(args.image_ref)
    report = {"environment": args.environment, "image_ref": args.image_ref, "valid": valid, "reason": reason, "dry_run": True, "external_side_effect": False}
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
