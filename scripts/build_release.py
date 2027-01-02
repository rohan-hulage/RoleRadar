"""Builds every file of a release in dist/release. It publishes nothing. Run: uv run python scripts/build_release.py"""

import json
import shutil
import subprocess
import zipfile
from pathlib import Path

from roleradar.upkeep import PYTHON, installed_version

PROJECT = Path(__file__).parents[1]
RELEASE = PROJECT / "dist/release"


def run(*command: str | Path) -> str:
    program = shutil.which(str(command[0])) or command[0]  # On Windows, npm is a script with another ending.
    done = subprocess.run([program, *command[1:]], cwd=PROJECT, check=True, stdout=subprocess.PIPE, encoding="utf-8")
    return done.stdout


def check(package: Path) -> None:
    """Stops a release that lacks a licence text, or that has a file besides the code, the scoring rules and the web pages."""
    with zipfile.ZipFile(package) as files:
        names = files.namelist()
        assert any(name.endswith(".dist-info/licenses/LICENSE") for name in names), "RoleRadar's own licence is missing."
        assert "Copyright" in files.read("roleradar/web/licences/tailwindcss.txt").decode()
        texts = files.read("roleradar/web/licences/libraries.md").decode()
    libraries = json.loads((PROJECT / "frontend/package.json").read_text(encoding="utf-8"))["dependencies"]
    missing = [library for library in libraries if f"## {library} - " not in texts]
    assert not missing, f"These licence texts are missing: {missing}"
    expected = ("roleradar/web/index.html", "roleradar/web/assets/", "roleradar/web/licences/", "roleradar/scoring.toml")
    others = [name for name in names if not name.startswith(expected) and not name.endswith(".py") and ".dist-info/" not in name]
    assert not others, f"These files do not belong in a release: {others}"


def main() -> None:
    shutil.rmtree(RELEASE, ignore_errors=True)
    RELEASE.mkdir(parents=True)
    run("npm", "--prefix", "frontend", "run", "build")
    run("uv", "build", "--quiet", "--wheel", "-o", RELEASE)
    (RELEASE / ".gitignore").unlink(missing_ok=True)  # uv adds one.
    check(next(RELEASE.glob("*.whl")))
    # The exact versions that the tests ran with, so that a newer library cannot break an old release.
    versions = ("--no-hashes", "--no-annotate", "--no-header", "--output-file", RELEASE / "libraries.txt")
    run("uv", "export", "--quiet", "--locked", "--no-dev", "--no-emit-project", *versions)
    values = {"@VERSION@": installed_version(), "@PYTHON@": PYTHON, "@UV@": run("uv", "--version").split()[1]}
    for name in ("install.sh", "install.ps1"):
        text = (PROJECT / "installers" / name).read_text(encoding="utf-8")
        for mark, value in values.items():
            text = text.replace(mark, value)
        (RELEASE / name).write_text(text, encoding="utf-8", newline="\n")
    shutil.copy(PROJECT / "server/Dockerfile", RELEASE)  # For a server. See docs/SERVER.md.
    print(f"RoleRadar {values['@VERSION@']} in {RELEASE}:", *sorted(file.name for file in RELEASE.iterdir()), sep="\n  ")


if __name__ == "__main__":
    main()
