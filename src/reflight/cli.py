"""Reflight command-line interface."""

import argparse
from pathlib import Path
import sys

from .runner import RunError, run
from .scenario import load_scenario
from .schema import ConfigError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reflight")
    subcommands = parser.add_subparsers(dest="command", required=True)
    command = subcommands.add_parser("run", help="run firmware in Renode")
    command.add_argument("--firmware", required=True, type=Path, help="firmware ELF")
    command.add_argument("--platform", required=True, type=Path, help="Renode REPL")
    command.add_argument("--config", required=True, type=Path, help="Reflight scenario YAML")
    command.add_argument("--output-dir", type=Path, help="override the parent directory for run folders")
    command.add_argument("--renode-path", type=Path, help="path to the Renode executable")
    command.add_argument("--verbose", action="store_true", help="show detailed Renode diagnostics")
    args = parser.parse_args(argv)

    try:
        result = run(args.firmware, args.platform, load_scenario(args.config),
                     output_dir=args.output_dir, renode_path=args.renode_path, verbose=args.verbose)
    except (ConfigError, RunError, OSError, ValueError) as exc:
        print(f"reflight: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("reflight: cancelled", file=sys.stderr)
        return 130

    print(f"Simulation stopped at {result.elapsed_ns / 1_000_000_000:g} s "
          f"({result.reason}). Outputs in {result.directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
