#!/usr/bin/env python3
"""One-click launcher: build the dashboard, check it, open it.

    python launch.py                 in a dashboard project folder: build, check, open
    python launch.py <project>       the same for another folder
    python launch.py --examples      build and check the two examples in this repository
    python launch.py --setup-extras  optional: install Playwright into a private environment

On Windows, double-click launch.cmd instead; it finds Python and runs this file.
Nothing is installed for a normal build: the build and the checker use only the
Python standard library and the files in this repository.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_PYTHON = (3, 9)
TRUSTED_HOSTS = ["pypi.org", "files.pythonhosted.org"]
EXTRAS = ["playwright"]


def say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), flush=True)


def extras_dir() -> str:
    """A private environment under the user profile: never AppData (a Store Python
    redirects it) and, on Windows, on drive C:."""
    return os.path.join(os.path.expanduser("~"), "venvs", "board-dashboard")


def extras_python() -> str:
    folder = extras_dir()
    if os.name == "nt":
        return os.path.join(folder, "Scripts", "python.exe")
    return os.path.join(folder, "bin", "python")


def run(cmd) -> int:
    return subprocess.call(cmd)


def pip_install(python: str, packages) -> int:
    """Install with normal certificate checks first. Only if the server's certificate
    cannot be verified (a corporate SSL proxy), retry trusting the two PyPI hosts."""
    base = [python, "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:"] + list(packages)
    proc = subprocess.run(base, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = proc.stdout.decode("utf-8", "replace")
    say(out.strip())
    if proc.returncode == 0:
        return 0
    cert_problem = any(key in out for key in ("CERTIFICATE_VERIFY_FAILED", "SSLError", "certificate verify failed", "SSLCertVerificationError"))
    own_setup = os.environ.get("PIP_CERT") or os.environ.get("PIP_INDEX_URL") or os.environ.get("REQUESTS_CA_BUNDLE")
    if not cert_problem:
        return proc.returncode
    if own_setup:
        say("pip could not verify the package server, and PIP_CERT or PIP_INDEX_URL is already set.")
        say("Ask IT for the correct certificate file or package index; nothing was retried.")
        return proc.returncode
    say("")
    say("pip could not verify the package server's certificate. A corporate SSL proxy causes this.")
    say("Retrying once with --trusted-host for %s only." % " and ".join(TRUSTED_HOSTS))
    retry = list(base)
    for host in TRUSTED_HOSTS:
        retry += ["--trusted-host", host]
    return run(retry)


def setup_extras() -> int:
    folder = extras_dir()
    if os.name == "nt" and os.path.splitdrive(os.path.abspath(folder))[0].upper() != "C:":
        say("The private environment must be on drive C:, but your profile is at %s." % folder)
        say("Set USERPROFILE to a folder on C: or ask IT; nothing was installed.")
        return 1
    python = extras_python()
    if not os.path.isfile(python):
        say("Creating a private Python environment at %s ..." % folder)
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        import venv
        venv.EnvBuilder(with_pip=True, clear=os.path.isdir(folder)).create(folder)
    if not os.path.isfile(python):
        say("The environment could not be created. Delete %s and try again." % folder)
        return 1
    code = pip_install(python, EXTRAS)
    if code != 0:
        say("The optional extra was not installed. The build and the checker work without it;")
        say("screenshots then use the installed Edge or Chrome.")
        return code
    say("Done. The checker will now use Playwright with the installed Edge or Chrome (no browser download).")
    return 0


def checker_python() -> str:
    """Use the extras environment for the checker when it exists, so Playwright is importable."""
    python = extras_python()
    return python if os.path.isfile(python) else sys.executable


def build_and_check(project: str, open_after: bool, no_browser: bool) -> int:
    project = os.path.abspath(project)
    if not os.path.isfile(os.path.join(project, "spec.json")):
        say("No spec.json in %s." % project)
        say("Start a project with:  python %s --init <folder>" % os.path.join(HERE, "scripts", "build.py"))
        return 2
    if os.name == "nt" and len(project) > 200:
        say("Note: this folder path is very long (%d characters); move the project nearer the drive root if files fail to open." % len(project))
    say("== Build: %s" % project)
    code = run([sys.executable, os.path.join(HERE, "scripts", "build.py"), project])
    if code != 0:
        say("")
        say("The build stopped (exit %d). Read the line above that starts with 'build:'; it says what to fix." % code)
        return code
    import json
    with open(os.path.join(project, "config.json"), "r", encoding="utf-8") as f:
        output = json.load(f).get("output", "dist/index.html")
    local = os.path.join(project, "config.local.json")
    if os.path.isfile(local):
        with open(local, "r", encoding="utf-8") as f:
            output = json.load(f).get("output", output)
    html = os.path.normpath(os.path.join(project, output))
    say("")
    say("== Check: %s" % html)
    cmd = [checker_python(), os.path.join(HERE, "scripts", "check.py"), html]
    if no_browser:
        cmd.append("--no-browser")
    code = run(cmd)
    say("")
    if code == 0:
        say("All checks passed. The dashboard is one file: %s" % html)
    else:
        say("The dashboard was built, but a check failed (see FAIL lines above): %s" % html)
    if open_after:
        try:
            import webbrowser
            from pathlib import Path
            webbrowser.open(Path(html).as_uri())
        except Exception as exc:  # opening is a convenience, never a failure
            say("Could not open the browser (%s). Open the file by hand." % exc)
    return code


def main(argv=None) -> int:
    if sys.version_info < MIN_PYTHON:
        say("This needs Python %d.%d or newer; this is %s." % (MIN_PYTHON[0], MIN_PYTHON[1], sys.version.split()[0]))
        return 2
    parser = argparse.ArgumentParser(description="Build, check and open a board-dashboard project.")
    parser.add_argument("project", nargs="?", help="project folder (default: the current folder)")
    parser.add_argument("--examples", action="store_true", help="build and check the two examples in this repository")
    parser.add_argument("--no-open", action="store_true", help="do not open the result in a browser")
    parser.add_argument("--no-browser", action="store_true", help="skip the headless browser run in the checker")
    parser.add_argument("--setup-extras", action="store_true", help="optional: install Playwright into a private environment")
    args = parser.parse_args(argv)
    if args.setup_extras:
        return setup_extras()
    if args.examples:
        worst = 0
        for name in ("peer", "nim-story"):
            worst = max(worst, build_and_check(os.path.join(HERE, "examples", name), False, args.no_browser))
        return worst
    project = args.project or os.getcwd()
    return build_and_check(project, not args.no_open, args.no_browser)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("Stopped.")
        sys.exit(130)
