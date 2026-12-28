"""Say which image tags a release gets, and refuse one that must not be published.

    python scripts/release.py [TAG]

Run it in the repository, with origin/main and every tag fetched. TAG is the pushed tag. Without
one, or with an empty one, it checks a dry run of the version in pyproject.toml.
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

NUMBER = r"(0|[1-9][0-9]*)"
RELEASE = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
# A final release, or an alpha, beta or release candidate of one.
VERSION = re.compile(rf"{RELEASE}((?:a|b|rc){NUMBER})?")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def release_tags(tag: str) -> tuple[str, list[str]]:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = str(project["version"])
    found = VERSION.fullmatch(version)
    if not found:
        raise SystemExit("release: the version in pyproject.toml must look like 1.2.3 or 1.2.3rc1")
    if tag and tag != f"v{version}":
        raise SystemExit(f"release: the tag must be v{version}, the version in pyproject.toml")
    if git("merge-base", "--is-ancestor", "HEAD", "origin/main").returncode:
        raise SystemExit("release: this commit isn't on main")
    tags = [version]
    if found[4]:
        return version, tags
    mine = (int(found[1]), int(found[2]), int(found[3]))
    listed = git("tag", "--list", "v*")
    listed.check_returncode()
    released = [
        (int(other[1]), int(other[2]), int(other[3]))
        for name in listed.stdout.split()
        if (other := re.fullmatch(f"v{RELEASE}", name))
    ]
    # A fix for an older line mustn't take a name away from a newer release.
    if not any(other > mine and other[:2] == mine[:2] for other in released):
        tags.append(f"{mine[0]}.{mine[1]}")
    if not any(other > mine for other in released):
        tags.append("latest")
    return version, tags


if __name__ == "__main__":
    version, tags = release_tags(sys.argv[1] if len(sys.argv) > 1 else "")
    # The form GitHub Actions reads as a step's outputs.
    print(f"version={version}")
    print(f"tags={' '.join(tags)}")
