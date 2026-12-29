"""The release script, and the files a release must not leave behind."""

import ast
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts/release.py"
IMAGE = "ghcr.io/xdaybreakerx/starsplice"


def git(repository: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repository, env=isolated(), check=True, capture_output=True)


def isolated() -> dict[str, str]:
    """Keep this machine's Git settings, such as signing, away from the invented repository."""
    return {
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Invented",
        "GIT_AUTHOR_EMAIL": "invented@example.com",
        "GIT_COMMITTER_NAME": "Invented",
        "GIT_COMMITTER_EMAIL": "invented@example.com",
    }


def repository(path: Path, version: str, tags: tuple[str, ...] = ()) -> Path:
    """A repository with one commit, which is main on origin."""
    (path / "pyproject.toml").write_text(
        f'[project]\nname = "starsplice"\nversion = "{version}"\n', encoding="utf-8"
    )
    git(path, "init", "--quiet", "--initial-branch=main")
    git(path, "add", "pyproject.toml")
    git(path, "commit", "--quiet", "--message=one")
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    for tag in tags:
        git(path, "tag", tag)
    return path


def release(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=path,
        env=isolated(),
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("version", "others", "tags"),
    [
        ("1.2.3", (), "1.2.3 1.2 latest"),
        ("1.2.3", ("v1.2.2", "v1.1.9", "v1.3.0rc1", "notes"), "1.2.3 1.2 latest"),
        ("1.2.3", ("v1.3.0",), "1.2.3 1.2"),
        ("1.2.3", ("v1.2.4",), "1.2.3"),
        ("1.9.0", ("v1.10.0",), "1.9.0 1.9"),
        ("2.0.0rc1", (), "2.0.0rc1"),
        ("2.0.0a2", (), "2.0.0a2"),
        ("2.0.0b1", (), "2.0.0b1"),
    ],
)
def test_the_tags_of_a_release(
    tmp_path: Path, version: str, others: tuple[str, ...], tags: str
) -> None:
    done = release(repository(tmp_path, version, (*others, f"v{version}")), f"v{version}")
    assert done.returncode == 0, done.stderr
    assert done.stdout == f"version={version}\ntags={tags}\n"


@pytest.mark.parametrize("args", [(), ("",)])
def test_a_dry_run_needs_no_tag(tmp_path: Path, args: tuple[str, ...]) -> None:
    done = release(repository(tmp_path, "1.2.3"), *args)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "version=1.2.3\ntags=1.2.3 1.2 latest\n"


@pytest.mark.parametrize("tag", ["v1.2.4", "1.2.3", "v1.2.3rc1", "v1.2", "v01.2.3", "v1.2.3 x"])
def test_a_tag_that_does_not_match_the_version_is_refused(tmp_path: Path, tag: str) -> None:
    done = release(repository(tmp_path, "1.2.3"), tag)
    assert done.returncode == 1
    assert done.stdout == ""
    assert "must be v1.2.3" in done.stderr


@pytest.mark.parametrize("version", ["1.2", "1.2.3.dev1", "1.2.3+local", "1.2.3-rc.1", "01.2.3"])
def test_a_version_of_another_shape_is_refused(tmp_path: Path, version: str) -> None:
    done = release(repository(tmp_path, version), f"v{version}")
    assert done.returncode == 1
    assert done.stdout == ""
    assert "pyproject.toml" in done.stderr


def test_a_commit_that_is_not_on_main_is_refused(tmp_path: Path) -> None:
    path = repository(tmp_path, "1.2.3")
    git(path, "commit", "--quiet", "--allow-empty", "--message=unmerged")
    done = release(path, "v1.2.3")
    assert done.returncode == 1
    assert done.stdout == ""
    assert "isn't on main" in done.stderr


def test_an_older_commit_on_main_is_accepted(tmp_path: Path) -> None:
    path = repository(tmp_path, "1.2.3")
    git(path, "commit", "--quiet", "--allow-empty", "--message=later")
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(path, "checkout", "--quiet", "HEAD~1")
    assert release(path, "v1.2.3").returncode == 0


def version() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(project["project"]["version"])


# Each of these names the image, so a version dropped from one is noticed.
NAMING = ["compose.yaml", "README.md", "docs/installation.md", "docs/maintenance.md"]
# Every other page people read. RELEASING.md and SPEC.md write about tags in general.
PAGES = sorted(
    f"docs/{page.name}"
    for page in (ROOT / "docs").glob("*.md")
    if page.name not in ("RELEASING.md", "SPEC.md")
)


@pytest.mark.parametrize("name", sorted({*NAMING, *PAGES, "SECURITY.md"}))
def test_the_examples_name_this_version(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    used = re.findall(rf"{IMAGE}:([\w.-]+)", text)
    assert used or name not in NAMING
    assert set(used) <= {version()}
    downloads = re.findall(r"raw\.githubusercontent\.com/[\w-]+/starsplice/([\w.-]+)/", text)
    assert set(downloads) <= {f"v{version()}"}


def test_compose_pulls_and_only_the_extra_file_builds() -> None:
    assert not re.search(r"^\s*build:", (ROOT / "compose.yaml").read_text(encoding="utf-8"), re.M)
    assert re.search(r"^\s*build:", (ROOT / "compose.build.yaml").read_text(encoding="utf-8"), re.M)


def printed() -> Iterator[str]:
    """Every fixed piece of text in the program."""
    for path in (ROOT / "src/starsplice").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value


def test_troubleshooting_quotes_real_messages() -> None:
    page = (ROOT / "docs/troubleshooting.md").read_text(encoding="utf-8")
    section = page.split("\n## Messages\n")[1].split("\n## ")[0]
    quoted = re.findall(r"^\| `([^`]+)`", section, re.M)
    assert len(quoted) > 20
    texts = list(printed())
    assert [message for message in quoted if not any(message in text for text in texts)] == []
