"""Run provider discovery: python -m src.bridge.discovery."""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .registry import discover


def main() -> int:
    parser = argparse.ArgumentParser(description="Discover G4F providers and model registries.")
    parser.add_argument("--timeout", type=float, default=12.0, help="per-source HTTP timeout in seconds")
    parser.add_argument("--no-remote", action="store_true", help="inspect only the installed Python runtime")
    parser.add_argument("--no-runtime", action="store_true", help="query remote registries only")
    parser.add_argument("--pretty", action="store_true", help="pretty-print JSON")
    parser.add_argument("--quiet", action="store_true", help="suppress discovery warnings")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR if args.quiet else logging.WARNING)
    report = discover(timeout=args.timeout, remote=not args.no_remote, runtime=not args.no_runtime)
    json.dump(report.to_dict(), sys.stdout, indent=2 if args.pretty else None, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0 if report.providers or report.models else 1


if __name__ == "__main__":
    raise SystemExit(main())
