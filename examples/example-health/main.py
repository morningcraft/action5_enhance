"""Minimal explicit health check for Foundation and its installed packages."""
import argparse
import json
from pathlib import Path

from a5_sdk import foundation_health


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"))
    args = parser.parse_args()
    result = foundation_health(args.root)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
