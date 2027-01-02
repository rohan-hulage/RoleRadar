"""The commands. The messages use plain letters only, because some Windows consoles cannot show others."""

import argparse
import os
import shutil
import sys
import time
import webbrowser
from pathlib import Path

from dotenv import load_dotenv

from roleradar import background, upkeep
from roleradar.background import BackgroundError
from roleradar.config import SOURCE, data_dir, env_file, own_folder

PORT = 8000
DELETE_TRIES = 60  # Half a second apart.


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roleradar", description="Finds jobs for you and tracks your applications.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, text: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=text, description=text.capitalize() + ".")

    port = {"type": int, "help": f"the number at the end of the page's address, usually {PORT}"}
    add("start", "start RoleRadar without a window, and open its page").add_argument("--port", **port)
    add("stop", "stop RoleRadar, once it has finished what it is doing")
    add("status", "say if RoleRadar is running, and where your data is")
    login = add("at-login", "choose if RoleRadar starts when you log in to this computer")
    login.add_argument("choice", choices=("on", "off"))
    login.add_argument("--port", **port)
    update = add("update", "install the newest version, after a copy of your data was made")
    update.add_argument("file", nargs="?", type=Path, help="a version that you have as a .whl file")
    add("remove", "remove RoleRadar from this computer. You choose if your data is kept")
    server = add("serve", "run RoleRadar in this window, until you press Ctrl+C")
    server.add_argument("--port", **port)
    server.add_argument("--background", action="store_true", help=argparse.SUPPRESS)

    chosen = parser.parse_args(argv)
    load_dotenv(env_file())
    folder = data_dir()
    try:
        match chosen.command:
            case "start":
                start(folder, chosen.port or background.free_port(background.last_port(folder) or PORT))
            case "stop":
                stop(folder)
            case "status":
                status(folder)
            case "at-login":
                at_login(chosen.choice == "on", chosen.port or background.last_port(folder) or PORT)
            case "update":
                return update_copy(folder, chosen.file)
            case "remove":
                return remove_copy(folder)
            case _:
                return serve(folder, chosen.port or PORT, chosen.background)
    except BackgroundError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def serve(folder: Path, port: int, in_background: bool = False) -> int:
    """Run the web app on this computer only."""
    import uvicorn

    from roleradar.api import create_app

    if in_background:
        background.write_to_log(folder)
    with background.only_copy(folder, port) as is_only:
        if not is_only:
            print(f"RoleRadar is already running. Open {background.address(folder)}")
            return 0
        if background.port_is_taken(port):
            raise BackgroundError(f"Another program already uses port {port}. Try: roleradar serve --port {port + 1}")
        app = create_app(folder)
        # Only this computer can open it, because it has no password. In a container the address is the container's own.
        host = os.environ.get("ROLERADAR_HOST", "127.0.0.1")
        server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
        app.state.stop = lambda: setattr(server, "should_exit", True)
        print(f"RoleRadar is at http://localhost:{port}  (press Ctrl+C to stop)")
        try:
            server.run()
        except KeyboardInterrupt:  # Ctrl+C. Everything was closed before this arrives here.
            pass
    return 0


def start(folder: Path, port: int) -> None:
    if background.is_running(folder):
        address = background.address(folder)
        print(f"RoleRadar is already running. Open {address}")
    else:
        print("Starting RoleRadar. The first time can take a minute.")
        address = background.start(folder, port)
        print(f"RoleRadar is running. Open {address}\nYou can close this window.")
    webbrowser.open(address)


def stop(folder: Path) -> None:
    if not background.is_running(folder):
        print("RoleRadar is not running.")
        return
    if work := background.ask_to_stop(folder):
        print(f"Finishing first: {', '.join(work)}. This can take a few minutes.")
    background.wait_until_stopped(folder)
    print("RoleRadar has stopped.")


def status(folder: Path) -> None:
    running = f"Running at {background.address(folder)}" if background.is_running(folder) else "Not running"
    print(f"RoleRadar {upkeep.installed_version()}\n{running}")
    print(f"Starts when you log in: {'yes' if background.starts_at_login() else 'no'}\nYour data: {folder}")


def at_login(on: bool, port: int) -> None:
    if not on:
        background.do_not_start_at_login()
        print("RoleRadar no longer starts when you log in.")
        return
    background.start_at_login(port)
    print("RoleRadar starts when you log in. To change that: roleradar at-login off")


def update_copy(folder: Path, file: Path | None) -> int:
    _only_if_installed("Update it with: git pull")
    if file:
        if file.suffix != ".whl" or not file.is_file():
            raise BackgroundError(f"There is no .whl file at {file}")
        release = upkeep.Release(file.name, str(file.resolve()))
    elif not (release := upkeep.newest_release()):
        print(f"There is nothing newer than your version, {upkeep.installed_version()}.")
        return 0
    if not _yes(f"You have {upkeep.installed_version()}. Install {release.version}?"):
        print("Nothing was changed.")
        return 0
    install = upkeep.install_command(release)
    was_running = background.is_running(folder)
    stop(folder)
    print(f"A copy of your data is in {upkeep.back_up(folder)}")
    again = [sys.executable, "-m", "roleradar.cli", "start"] if was_running else None  # On the same port as before.
    if not upkeep.run_last(install, again):
        raise BackgroundError("The update was not installed. The reason is above. Your data was not changed.")
    return 0


def remove_copy(folder: Path) -> int:
    _only_if_installed("Delete its folder to remove it")
    if not _yes("Remove RoleRadar from this computer?"):
        print("Nothing was changed.")
        return 0
    remove, delete = upkeep.remove_command(), False
    if folder == own_folder():  # A folder that you chose yourself can hold other things, so it is never deleted.
        print(f"\nYour resume, jobs, applications and saved answers are in {folder}")
        delete = _ask("Type DELETE to delete them for good, or press Enter to keep them: ") == "DELETE"
    stop(folder)
    background.do_not_start_at_login()
    if delete:
        _delete_data(folder)
    else:
        print(f"Your data was kept in {folder}")
    if not upkeep.run_last(remove):
        raise BackgroundError("RoleRadar itself was not removed. The reason is above.")
    return 0


def _delete_data(folder: Path) -> None:
    from roleradar.mail.gmail import Gmail

    if not Gmail(folder).disconnect():
        print("Google could not be told to end the permission to read your email. End it yourself at")
        print("https://myaccount.google.com/connections")
    for _ in range(DELETE_TRIES):
        try:
            shutil.rmtree(folder)
        except PermissionError:  # Windows keeps the files until the program that used them has fully ended.
            time.sleep(0.5)
        else:
            print("Your data was deleted.")
            return
    raise BackgroundError(f"Not all of your data could be deleted. Delete this folder yourself: {folder}")


def _only_if_installed(instead: str) -> None:
    if SOURCE:
        raise BackgroundError(f"This copy runs from its code in {SOURCE}. {instead}")


def _yes(question: str) -> bool:
    return _ask(f"{question} [y/N] ").lower() in ("y", "yes")


def _ask(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:  # Nobody is there to answer.
        print()
        return ""


if __name__ == "__main__":
    sys.exit(main())
