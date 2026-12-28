import subprocess


def test_installed_command_reports_its_version() -> None:
    result = subprocess.run(["starsplice", "--version"], capture_output=True, text=True, check=True)

    assert result.stdout == "starsplice 0.1.0\n"
