"""The starsplice command."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="starsplice", description="Copy your Letterboxd ratings to Plex."
    )
    parser.add_argument(
        "--version", action="version", version=f"starsplice {version('starsplice')}"
    )
    parser.parse_args(argv)
    parser.print_help()
    return 0
