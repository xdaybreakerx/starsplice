"""Build the image and run it with the shipped compose.yaml against the fakes. Needs Docker.

`mise run smoke` runs this. It isn't named test_*, so `mise run check` leaves it alone.

The test copies the files Git would put in a fresh clone into a temporary folder, then does there
what docs/installation.md says: it makes the secret file, the data folder and .env. A test-only
override file changes nothing but the image's name, the network and where the requests go. Its stack
for Portainer and Unraid is run too, with its folder and container name swapped. The README's quick
start is run as written, with invented values and its container name swapped, followed by its own
commands and those in docs/maintenance.md for back up and restore. Everything it creates in Docker
starts with starsplice-test- and is removed at the end.
"""

import io
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import tarfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fake_plex import SERVER_TOKEN, FakePlex, Film, fake_plex

ROOT = Path(__file__).parent.parent
SERVICE = "starsplice"
TITLE = "Paper Harbour"
IMAGE = "ghcr.io/xdaybreakerx/starsplice"
# The machine field of an ELF file.
ELF_MACHINE = {"amd64": 62, "arm64": 183}


def command(
    *args: str,
    check: bool = True,
    timeout: float = 600,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env or clean_environment(),
        cwd=cwd,
    )
    if check and result.returncode:
        pytest.fail(f"{' '.join(args)} failed:\n{result.stdout}\n{result.stderr}")
    return result


def clean_environment() -> dict[str, str]:
    """What Docker needs, and none of the settings compose.yaml would take from the shell."""
    kept = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "XDG_RUNTIME_DIR")
    return {name: os.environ[name] for name in kept if name in os.environ}


def docker(*args: str, check: bool = True) -> str:
    return command("docker", *args, check=check).stdout.strip()


def inspect(name: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(docker("inspect", name))[0]
    return found


def wait_for(condition: Callable[[], object], what: str, limit: float = 60) -> None:
    deadline = time.monotonic() + limit
    while not condition():
        assert time.monotonic() < deadline, f"gave up waiting for {what}"
        time.sleep(0.2)


def clone(folder: Path) -> None:
    """Copy what Git would clone, so never the ignored data, secrets or .env of this checkout."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for name in filter(None, listed.split("\0")):
        if (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, folder / name)


@dataclass
class Stack:
    prefix: str
    clone: Path
    image: str
    other_image: str
    arch: str
    other_arch: str
    network: str
    # The address the fakes listen on, and the name a container has for it.
    address: str
    host: str
    token: str

    def own(self, path: Path, owner: str) -> None:
        """Give a folder or file to a user, as the docs do with sudo."""
        # Root, but only inside a container that sees nothing but this path.
        docker(
            "run", "--rm", "--network=none", "--user=0:0", f"--volume={path}:/given",
            "--entrypoint=chown", self.image, "-R", owner, "/given",
        )  # fmt: skip


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    for needed in (["docker", "version"], ["docker", "compose", "version"]):
        try:
            found = command(*needed, check=False).returncode == 0
        except FileNotFoundError:
            found = False
        if not found:
            pytest.fail("the smoke test needs Docker with Compose, and it must be running")

    prefix = f"starsplice-test-{secrets.token_hex(4)}"
    arch = docker("version", "--format", "{{.Server.Arch}}")
    other = {"amd64": "arm64", "arm64": "amd64"}[arch]
    folder = tmp_path_factory.mktemp("clone")
    clone(folder)
    # Invented, and new each time, so that finding it anywhere means it came from this run.
    token = f"invented-token-{secrets.token_hex(16)}"
    # What a clone holds once it has been used. None of it may reach the image.
    for name in ("secrets/plex_token", ".env", "data/starsplice.db", "imports/ratings.csv"):
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(f"PLEX_TOKEN={token}\n", encoding="utf-8")
    (folder / "private.db").write_text(token, encoding="utf-8")
    (folder / "src/starsplice/private.csv").write_text(token, encoding="utf-8")

    built = Stack(
        prefix,
        folder,
        image=f"{prefix}:{arch}",
        other_image=f"{prefix}:{other}",
        arch=arch,
        other_arch=other,
        network=f"{prefix}-network",
        address="",
        host="",
        token=token,
    )
    try:
        docker("network", "create", built.network)
        gateway = docker(
            "network", "inspect", built.network, "--format", "{{(index .IPAM.Config 0).Gateway}}"
        )
        built.address, built.host = reachable(gateway)
        # The shipped build section, with only the image's name changed.
        (folder / "build.override.yaml").write_text(
            f"services:\n  {SERVICE}:\n    image: {built.image}\n", encoding="utf-8"
        )
        write_env(built, "http://unused:32400", "")
        command(
            "docker", "compose", "--project-name", prefix, "--project-directory", str(folder),
            "--file", str(folder / "compose.yaml"), "--file", str(folder / "compose.build.yaml"),
            "--file", str(folder / "build.override.yaml"),
            "build",
        )  # fmt: skip
        # The build stage runs on this machine's platform, so this needs no emulation.
        docker("build", "--platform", f"linux/{other}", "--tag", built.other_image, str(folder))
        yield built
    finally:
        for container in docker("ps", "-aq", "--filter", f"name={prefix}", check=False).split():
            docker("rm", "--force", "--volumes", container, check=False)
        docker("volume", "rm", "--force", f"{prefix}-locked", check=False)
        docker("network", "rm", built.network, check=False)
        docker("image", "rm", "--force", built.image, built.other_image, check=False)


def reachable(gateway: str) -> tuple[str, str]:
    """Choose where the fakes listen, without opening them to the whole network."""
    with socket.socket() as probe:
        try:
            # On Linux, the network's gateway is an address of this machine, and only its own.
            probe.bind((gateway, 0))
            return gateway, gateway
        except OSError:
            # Docker runs in a virtual machine, which passes this name on to our loopback.
            return "127.0.0.1", "host.docker.internal"


def write_env(stack: Stack, plex_url: str, user: str) -> None:
    lines = [f"PLEX_URL={plex_url}", "PLEX_LIBRARY=Movies", f"PLEX_TOKEN={stack.token}"]
    if user:
        lines.append(f"STARSPLICE_USER={user}")
    (stack.clone / ".env").write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


@dataclass
class Project:
    """One use of the shipped compose.yaml, with its own data folder."""

    stack: Stack
    plex: FakePlex
    name: str
    user: str

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        folder = self.stack.clone
        files = ["compose.yaml", "test.override.yaml"]
        if (folder / "apply.override.yaml").exists():
            files.append("apply.override.yaml")
        return command(
            "docker", "compose", "--project-name", self.name, "--project-directory", str(folder),
            *(part for file in files for part in ("--file", str(folder / file))),
            *args,
            check=check,
        )  # fmt: skip

    def enable_writes(self) -> None:
        (self.stack.clone / "apply.override.yaml").write_text(
            f'services:\n  {SERVICE}:\n    environment:\n      APPLY_ENABLED: "true"\n',
            encoding="utf-8",
        )

    def import_ratings(self, stars: str, exported: str) -> None:
        imports = self.stack.clone / "imports"
        (imports / "ratings.csv").write_text(
            "Date,Name,Year,Letterboxd URI,Rating\n"
            f"2024-01-02,{TITLE},2001,https://boxd.it/test1,{stars}\n",
            encoding="utf-8",
        )
        done = self.compose(
            "run", "--rm", "--volume", f"{imports}:/imports:ro", SERVICE,
            "import", "/imports/ratings.csv", "--exported-at", exported,
        )  # fmt: skip
        assert "imported: 1" in done.stdout

    def up(self) -> str:
        self.compose("up", "--detach", "--no-build")
        return self.compose("ps", "--quiet", SERVICE).stdout.strip()

    def logs(self) -> str:
        done = self.compose("logs", "--no-log-prefix")
        return done.stdout + done.stderr


@contextmanager
def project(stack: Stack, suffix: str, user: str = "") -> Iterator[Project]:
    data, secret = stack.clone / "data", stack.clone / "secrets/plex_token"
    shutil.rmtree(data)
    data.mkdir()
    secret.write_text(f"{stack.token}\n", encoding="utf-8")
    secret.chmod(0o600)
    (stack.clone / "apply.override.yaml").unlink(missing_ok=True)
    with fake_plex(Film(10, TITLE, 2001, tmdb_id=5), address=stack.address) as plex:
        plex.account_token = stack.token
        seen = {url: url.replace(stack.address, stack.host, 1) for url in (plex.url, plex.tv_url)}
        write_env(stack, seen[plex.url], user)
        (stack.clone / "test.override.yaml").write_text(
            f"""\
services:
  {SERVICE}:
    image: {stack.image}
    environment:
      PYTHONPATH: /redirect
      FAKE_HOST: {stack.host}
      FAKE_PLEX_TV: {seen[plex.tv_url]}
    volumes:
      - {stack.clone / "tests/redirect"}:/redirect:ro
    extra_hosts:
      - plex.tv:127.0.0.1
      - letterboxd.com:127.0.0.1
networks:
  default:
    name: {stack.network}
    external: true
""",
            encoding="utf-8",
        )
        running = Project(stack, plex, f"{stack.prefix}-{suffix}", user or "1000:1000")
        try:
            stack.own(data, running.user)
            stack.own(secret, running.user)
            yield running
        finally:
            running.compose("down", "--volumes", "--remove-orphans", check=False)
            # So that this test can read and remove what the container left.
            stack.own(data, f"{os.getuid()}:{os.getgid()}")
            stack.own(secret, f"{os.getuid()}:{os.getgid()}")


def healthy(container: str) -> None:
    def check() -> bool:
        state = inspect(container)["State"]
        assert state["Status"] == "running", docker("logs", container, check=False)
        return bool(state["Health"]["Status"] == "healthy")

    wait_for(check, "a healthy container")


def stop(container: str) -> None:
    started = time.monotonic()
    docker("stop", container)
    assert time.monotonic() - started < 5
    assert inspect(container)["State"]["ExitCode"] == 0


@dataclass
class Image:
    """Everything in a saved image: each file in each layer, and the files that describe it."""

    files: dict[str, bytes]
    blobs: list[bytes]


def saved(name: str, folder: Path) -> Image:
    archive = folder / "image.tar"
    docker("image", "save", "--output", str(archive), name)
    files: dict[str, bytes] = {}
    blobs = []
    with tarfile.open(archive) as outer:
        for member in outer:
            if not member.isfile():
                continue
            blob = read(outer, member)
            try:
                # A layer is a tar file, compressed or not.
                with tarfile.open(fileobj=io.BytesIO(blob)) as layer:
                    for entry in layer:
                        files[entry.name] = read(layer, entry) if entry.isfile() else b""
            except tarfile.ReadError:
                blobs.append(blob)
    archive.unlink()
    return Image(files, blobs)


def read(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    file = archive.extractfile(member)
    assert file
    with file:
        return file.read()


@pytest.mark.parametrize("native", [True, False], ids=["native", "other platform"])
def test_each_image_holds_only_what_it_needs(stack: Stack, tmp_path: Path, native: bool) -> None:
    name = stack.image if native else stack.other_image
    arch = stack.arch if native else stack.other_arch
    found = inspect(name)
    config = found["Config"]
    assert found["Architecture"] == arch
    assert config["User"] == "1000:1000"
    assert config["Entrypoint"] == ["starsplice"]
    assert config["Cmd"] == ["serve"]
    assert not config.get("ExposedPorts")
    assert "STARSPLICE_DB=/data/starsplice.db" in config["Env"]
    assert config["Healthcheck"]["Test"] == ["CMD", "starsplice", "status", "--check"]
    labels = config["Labels"]
    assert labels["org.opencontainers.image.title"] == "Starsplice"
    assert labels["org.opencontainers.image.description"]
    assert labels["org.opencontainers.image.source"] == (
        "https://github.com/xdaybreakerx/starsplice"
    )
    assert labels["org.opencontainers.image.licenses"] == "MIT"

    image = saved(name, tmp_path)
    history = docker("history", "--no-trunc", name)
    for content in [history.encode(), *image.blobs, *image.files.values()]:
        assert stack.token.encode() not in content
    names = set(image.files)
    programs = {Path(path).name for path in names if Path(path).parent.name in ("bin", "sbin")}
    assert not programs & {"uv", "uvx", "gcc", "make", "git"}
    # No file of this repository's tests or documentation. A dependency may ship its own tests.
    unwanted = {path.name for path in (stack.clone / "tests").rglob("*.py")} - {"__init__.py"}
    assert not {path for path in names if Path(path).name in unwanted}
    assert not {path for path in names if Path(path).name in ("README.md", "SPEC.md", ".git")}
    assert not {path for path in names if path.startswith("data/")}
    # The licence texts that distributing the image asks for.
    assert "usr/local/lib/python3.15/LICENSE.txt" in names
    site = "app/.venv/lib/python3.15/site-packages/"
    installed = {path[len(site) :].split("/")[0] for path in names if path.startswith(site)}
    for package in (found for found in installed if found.endswith(".dist-info")):
        licences = f"{site}{package}/licenses/"
        assert any(path.startswith(licences) for path in names), package
    # Some are links to another package's folder, so ask inside the image. Both platforms come
    # from one base image, so the native one stands for both.
    missing = docker(
        "run", "--rm", "--network=none", "--entrypoint=sh", stack.image, "-c",
        "for p in $(dpkg-query --show --showformat='${Package} ');"
        ' do test -s "/usr/share/doc/$p/copyright" || echo "$p"; done',
    )  # fmt: skip
    assert missing == ""
    # The compiled parts are for the image's platform, though the build ran on this machine's.
    compiled = [data for path, data in image.files.items() if "app/" in path and ".so" in path]
    assert compiled
    assert {int.from_bytes(data[18:20], "little") for data in compiled} == {ELF_MACHINE[arch]}


def test_the_base_images_are_pinned(stack: Stack) -> None:
    lines = (stack.clone / "Dockerfile").read_text(encoding="utf-8").splitlines()
    bases = [
        next(word for word in line.split()[1:] if not word.startswith("--"))
        for line in lines
        if line.startswith("FROM ")
    ]
    assert all("@sha256:" in base and ":" in base.split("@")[0] for base in bases), bases
    assert len({base for base in bases if base.startswith("python:")}) == 1
    # Emulation, where Docker has it, would hide a build stage for the wrong platform.
    building = [line for line in lines if line.startswith("FROM ")][:-1]
    assert all("--platform=$BUILDPLATFORM" in line for line in building), building


@pytest.mark.parametrize(
    ("user", "expected"),
    [([], "uid=1000 gid=1000"), (["--user=99:100"], "uid=99 gid=100")],
    ids=["default", "99:100"],
)
def test_the_image_runs_as_an_ordinary_user(stack: Stack, user: list[str], expected: str) -> None:
    shown = docker("run", "--rm", "--network=none", *user, "--entrypoint=id", stack.image)
    uid, gid = expected.split()
    assert shown.startswith(uid)
    assert f" {gid}" in shown


@pytest.mark.parametrize(("user", "expected"), [("", ("1000", "1000")), ("99:100", ("99", "100"))])
def test_compose_takes_the_user(stack: Stack, user: str, expected: tuple[str, str]) -> None:
    with project(stack, "user", user) as running:
        uid = running.compose("run", "--rm", "--entrypoint=id", SERVICE, "-u").stdout.strip()
        gid = running.compose("run", "--rm", "--entrypoint=id", SERVICE, "-g").stdout.strip()
        assert (uid, gid) == expected


def test_compose_previews_becomes_healthy_and_stops_at_once(stack: Stack) -> None:
    with project(stack, "preview") as running:
        config = json.loads(running.compose("config", "--format", "json").stdout)
        service = config["services"][SERVICE]
        assert not service.get("ports")
        assert service["environment"]["APPLY_ENABLED"] == "false"
        assert service["environment"]["CONFLICT_POLICY"] == "preserve"
        assert "PLEX_TOKEN" not in service["environment"]
        assert service["user"] == "1000:1000"
        assert service["restart"] == "unless-stopped"

        checked = running.compose("run", "--rm", SERVICE, "check").stdout
        assert "library: Movies (1 films)" in checked
        running.import_ratings("3.5", "2024-01-03T00:00:00Z")
        running.compose("run", "--rm", SERVICE, "sync", "--report", "/data/report.csv")
        # Only the container's user may read the report.
        report = running.compose("run", "--rm", "--entrypoint=cat", SERVICE, "/data/report.csv")
        assert TITLE in report.stdout
        assert running.plex.writes == []

        container = running.up()
        healthy(container)
        wait_for(lambda: "preview: to write: 1," in running.logs(), "the preview")
        assert running.plex.writes == []

        found = inspect(container)
        host = found["HostConfig"]
        assert not host["PortBindings"]
        assert not any(found["NetworkSettings"]["Ports"].values())
        assert host["ReadonlyRootfs"]
        assert host["CapDrop"] == ["ALL"]
        assert "no-new-privileges:true" in host["SecurityOpt"]
        process = dict(
            line.split(":", 1)
            for line in docker("exec", container, "cat", "/proc/1/status").splitlines()
        )
        assert process["Uid"].split()[1] == "1000"
        assert int(process["CapEff"], 16) == 0
        assert process["NoNewPrivs"].strip() == "1"

        # The token is in the file, and nowhere else.
        secret = docker("exec", container, "cat", "/run/secrets/plex_token")
        assert secret == stack.token
        environment = docker("exec", container, "cat", "/proc/1/environ")
        everything = [environment, docker("exec", container, "env"), json.dumps(found)]
        stop(container)
        assert running.plex.writes == []
        everything += [running.logs(), json.dumps(inspect(container))]
        exported = stack.clone.parent / f"{running.name}.tar"
        docker("export", "--output", str(exported), container)
        with tarfile.open(exported) as files:
            for member in files:
                if member.isfile():
                    assert stack.token.encode() not in read(files, member), member.name
        exported.unlink()
        for text in everything:
            assert stack.token not in text
            assert SERVER_TOKEN not in text
    for path in (stack.clone / "data").iterdir():
        assert stack.token.encode() not in path.read_bytes(), path.name


def test_it_writes_once_enabled_and_keeps_its_state(stack: Stack) -> None:
    with project(stack, "apply", "99:100") as running:
        running.import_ratings("3.5", "2024-01-03T00:00:00Z")
        running.enable_writes()
        first = running.up()
        wait_for(lambda: "applied: written: 1," in running.logs(), "the write")
        assert len(running.plex.writes) == 1
        assert running.plex.film(10).rating == 7
        stop(first)

        running.compose("down")
        assert not docker("ps", "-aq", "--filter", f"id={first}")
        # Only the record of the first write lets a changed rating replace it.
        running.import_ratings("4.5", "2024-01-04T00:00:00Z")
        second = running.up()
        assert second != first
        wait_for(lambda: "applied: written: 1," in running.logs(), "the update")
        assert running.plex.film(10).rating == 9
        assert len(running.plex.writes) == 2
        healthy(second)
        shown = running.compose("exec", SERVICE, "starsplice", "status").stdout
        assert "serve: running" in shown
        stop(second)
        assert stack.token not in running.logs()


def test_a_data_folder_it_cannot_write_is_explained(stack: Stack) -> None:
    volume = f"{stack.prefix}-locked"
    docker("volume", "create", volume)
    try:
        # A file in it, or Docker would give the empty volume to the image's user again.
        docker(
            "run", "--rm", "--network=none", "--user=0:0", f"--volume={volume}:/data",
            "--entrypoint=sh", stack.image, "-c", "touch /data/kept && chown -R 0:0 /data",
        )  # fmt: skip
        done = command(
            "docker", "run", "--rm", f"--name={stack.prefix}-locked", "--network=none",
            "--read-only", f"--volume={volume}:/data",
            "--env=PLEX_URL=http://127.0.0.1:1", "--env=PLEX_TOKEN=invented",
            "--env=PLEX_LIBRARY=Movies", stack.image,
            check=False,
            timeout=30,
        )  # fmt: skip
        assert done.returncode == 1
        assert done.stdout == ""
        assert len(done.stderr.splitlines()) == 1, done.stderr
        assert "check the folder's owner" in done.stderr
    finally:
        # Still running if it didn't stop by itself.
        docker("rm", "--force", volume, check=False)
        docker("volume", "rm", "--force", volume)


def test_compose_pulls_a_release_unless_told_to_build(stack: Stack) -> None:
    def images() -> list[str]:
        listed = command("docker", "compose", "config", "--images", cwd=stack.clone)
        return listed.stdout.split()

    env = stack.clone / ".env"
    write_env(stack, "http://unused:32400", "")
    assert [name.split(":")[0] for name in images()] == ["ghcr.io/xdaybreakerx/starsplice"]
    env.write_text(
        env.read_text(encoding="utf-8") + "COMPOSE_FILE=compose.yaml:compose.build.yaml\n",
        encoding="utf-8",
    )
    assert images() == ["starsplice:local"]


def example(page: str, marker: str) -> str:
    """The compose file that follows a marker in a page."""
    after = page.split(f"\n<!-- {marker} -->\n```yaml\n")
    assert len(after) == 2
    return after[1].split("\n```\n")[0] + "\n"


def test_the_stack_example_previews_only(stack: Stack, tmp_path: Path) -> None:
    page = (stack.clone / "docs/installation.md").read_text(encoding="utf-8")
    text = example(page, "stack")
    assert "build:" not in text
    # The folder and the container's name are swapped, and nothing else.
    folder = tmp_path / "appdata"
    data, secret = folder / "data", folder / "plex_token"
    data.mkdir(parents=True)
    secret.write_text(f"{stack.token}\n", encoding="utf-8")
    secret.chmod(0o600)
    name = f"{stack.prefix}-stack"
    for old, new in (
        ("/mnt/user/appdata/starsplice", str(folder)),
        ("container_name: starsplice\n", f"container_name: {name}\n"),
    ):
        assert old in text
        text = text.replace(old, new)
    (folder / "stack.yaml").write_text(text, encoding="utf-8")

    with fake_plex(Film(10, TITLE, 2001, tmdb_id=5), address=stack.address) as plex:
        plex.account_token = stack.token
        seen = {url: url.replace(stack.address, stack.host, 1) for url in (plex.url, plex.tv_url)}
        (folder / "test.override.yaml").write_text(
            f"""\
services:
  {SERVICE}:
    image: {stack.image}
    environment:
      PLEX_URL: {seen[plex.url]}
      PYTHONPATH: /redirect
      FAKE_HOST: {stack.host}
      FAKE_PLEX_TV: {seen[plex.tv_url]}
    volumes:
      - {stack.clone / "tests/redirect"}:/redirect:ro
    extra_hosts:
      - plex.tv:127.0.0.1
      - letterboxd.com:127.0.0.1
networks:
  default:
    name: {stack.network}
    external: true
""",
            encoding="utf-8",
        )

        def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
            return command(
                "docker", "compose", "--project-name", name, "--project-directory", str(folder),
                "--file", str(folder / "stack.yaml"), "--file", str(folder / "test.override.yaml"),
                *args,
                check=check,
            )  # fmt: skip

        try:
            stack.own(data, "99:100")
            stack.own(secret, "99:100")
            compose("up", "--detach")
            healthy(name)
            found = inspect(name)
            assert not found["HostConfig"]["PortBindings"]
            assert not any(found["NetworkSettings"]["Ports"].values())
            assert found["HostConfig"]["ReadonlyRootfs"]
            assert found["HostConfig"]["CapDrop"] == ["ALL"]
            assert "no-new-privileges:true" in found["HostConfig"]["SecurityOpt"]
            assert found["Config"]["User"] == "99:100"
            assert "APPLY_ENABLED=false" in found["Config"]["Env"]

            # Put an export in the data folder and import it.
            docker(
                "run", "--rm", "--network=none", "--user=99:100", f"--volume={data}:/data",
                "--entrypoint=sh", stack.image, "-c",
                "printf '%s\\n' 'Date,Name,Year,Letterboxd URI,Rating'"
                f" '2024-01-02,{TITLE},2001,https://boxd.it/test1,3.5' > /data/ratings.csv",
            )  # fmt: skip
            done = docker(
                "exec", name, "starsplice", "import", "/data/ratings.csv",
                "--exported-at", "2024-01-03T00:00:00Z",
            )  # fmt: skip
            assert "imported: 1" in done
            # The next run has a rating to write, and must not write it.
            docker("restart", name)

            def previewed() -> bool:
                return "preview: to write: 1," in compose("logs", "--no-log-prefix").stdout

            wait_for(previewed, "a preview of the rating")
            stop(name)
            assert plex.writes == []
        finally:
            compose("down", "--volumes", "--remove-orphans", check=False)
            stack.own(data, f"{os.getuid()}:{os.getgid()}")
            stack.own(secret, f"{os.getuid()}:{os.getgid()}")


def blocks(page: str) -> list[str]:
    """Each command in a page's shell blocks, with continued lines joined."""
    found = re.findall(r"^```sh\n(.*?)^```$", page, re.M | re.S)
    return [line for block in found for line in block.replace("\\\n", "").splitlines()]


def test_the_quick_start_works_as_written(stack: Stack, tmp_path: Path) -> None:
    readme = (stack.clone / "README.md").read_text(encoding="utf-8")
    maintenance = (stack.clone / "docs/maintenance.md").read_text(encoding="utf-8")
    text = example(readme, "quickstart")
    assert "build:" not in text
    name = f"{stack.prefix}-quick"
    (tmp_path / "ratings.csv").write_text(
        "Date,Name,Year,Letterboxd URI,Rating\n"
        f"2024-01-02,{TITLE},2001,https://boxd.it/test1,3.5\n",
        encoding="utf-8",
    )

    with fake_plex(Film(10, TITLE, 2001, tmdb_id=5), address=stack.address) as plex:
        plex.account_token = stack.token
        seen = {url: url.replace(stack.address, stack.host, 1) for url in (plex.url, plex.tv_url)}
        # The values a reader fills in, and the container's name. Nothing else.
        for old, new in (
            ('"http://192.168.1.10:32400"', f'"{seen[plex.url]}"'),
            ('"your-plex-token"', f'"{stack.token}"'),
            ("container_name: starsplice\n", f"container_name: {name}\n"),
        ):
            assert old in text
            text = text.replace(old, new)
        (tmp_path / "compose.yaml").write_text(text, encoding="utf-8")
        (tmp_path / "test.override.yaml").write_text(
            f"""\
services:
  {SERVICE}:
    image: {stack.image}
    environment:
      PYTHONPATH: /redirect
      FAKE_HOST: {stack.host}
      FAKE_PLEX_TV: {seen[plex.tv_url]}
    volumes:
      - {stack.clone / "tests/redirect"}:/redirect:ro
    extra_hosts:
      - plex.tv:127.0.0.1
      - letterboxd.com:127.0.0.1
networks:
  default:
    name: {stack.network}
    external: true
""",
            encoding="utf-8",
        )

        def run(line: str) -> str:
            """Run a command from the docs, on this test's files and container."""
            words = shlex.split(line.replace("$PWD", str(tmp_path)), comments=True)
            if words[:2] == ["docker", "compose"]:
                words[2:2] = [
                    "--project-name", name, "--project-directory", str(tmp_path),
                    "--file", str(tmp_path / "compose.yaml"),
                    "--file", str(tmp_path / "test.override.yaml"),
                ]  # fmt: skip
            before = ""
            for index, word in enumerate(words):
                # The container, where the command names it rather than the program or service.
                if word == SERVICE and before in ("exec", "--volumes-from"):
                    words[index] = name
                elif word.startswith("starsplice:/"):
                    words[index] = word.replace(SERVICE, name, 1)
                elif word.startswith(f"{IMAGE}:"):
                    words[index] = stack.image
                before = word
            return command(*words, cwd=tmp_path).stdout

        def ran() -> bool:
            return "preview: " in docker("logs", name)

        quick = blocks(readme.split("\n## Quick start\n")[1].split("\n## ")[0])
        assert quick[0] == "docker compose up -d"
        try:
            run(quick[0])
            # So that the import doesn't meet the first run.
            wait_for(ran, "the first run")
            healthy(name)
            shown = [run(line) for line in quick[1:]]
            assert "library: Movies (1 films)" in shown[0]
            assert "imported: 1" in shown[2]
            assert "to write: 1," in shown[3].replace("\n", ",")
            assert TITLE in (tmp_path / "report.csv").read_text(encoding="utf-8")
            assert plex.writes == []
            found = inspect(name)
            assert found["Config"]["User"] == "1000:1000"
            assert not found["HostConfig"]["PortBindings"]
            assert found["HostConfig"]["ReadonlyRootfs"]

            # Turn on writes.
            old = 'APPLY_ENABLED: "false"'
            assert old in text
            enabled = text.replace(old, 'APPLY_ENABLED: "true"')
            (tmp_path / "compose.yaml").write_text(enabled, encoding="utf-8")
            run(quick[0])
            wait_for(lambda: "applied: written: 1," in docker("logs", name), "the write")
            assert plex.film(10).rating == 7

            # Back up, lose the volume and restore it.
            for section in ("Back up", "Restore"):
                part = maintenance.split(f"\n## {section}\n")[1].split("\n## ")[0]
                for line in blocks(part):
                    run(line)
            healthy(name)
            restored = run("docker exec starsplice starsplice sync")
            assert "unchanged: 1" in restored
            assert "conflicting: 0" in restored
            assert len(plex.writes) == 1
        finally:
            command(
                "docker", "compose", "--project-name", name, "--project-directory", str(tmp_path),
                "--file", str(tmp_path / "compose.yaml"),
                "--file", str(tmp_path / "test.override.yaml"),
                "down", "--volumes", "--remove-orphans",
                check=False,
            )  # fmt: skip
