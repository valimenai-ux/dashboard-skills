#!/usr/bin/env python3
"""Copy the skill to where Claude Code and GitHub Copilot look for skills.

    python scripts/install.py --project <folder>   into <folder>/.github/skills and <folder>/.claude/skills,
                                                   plus <folder>/.github/instructions/board-dashboard.instructions.md
    python scripts/install.py --user               into ~/.copilot/skills and ~/.claude/skills
    python scripts/install.py --project <folder> --check     report drift, change nothing (exit 1 on drift)
    python scripts/install.py --seal               re-seal assets/integrity.json after a deliberate asset change

Copies, never symlinks; needs no administrator rights. A copy carries a marker file,
so this script refuses to overwrite a folder it did not create and notices local edits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

NAME = "board-dashboard"
MARKER = ".board-dashboard-managed.json"
IDENTITY = "board-dashboard-copy-v1"
SKIP_DIRS = {".git", "__pycache__", "tests", "docs", "dist", "screenshots", "_bad", ".board-dashboard", ".venv"}
SKIP_FILES = {"PLAN.md", ".DS_Store", MARKER, "check_report.json"}
INSTRUCTIONS = "board-dashboard.instructions.md"


def inventory(root: str) -> dict:
    out = {}
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name in SKIP_FILES or name.endswith((".pyc", ".pyo")):
                continue
            path = os.path.join(base, name)
            if os.path.islink(path):
                raise ValueError("symlinks are not portable: %s" % path)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, "rb") as f:
                out[rel] = hashlib.sha256(f.read()).hexdigest()
    return out


def read_marker(target: str) -> dict:
    try:
        with open(os.path.join(target, MARKER), "r", encoding="utf-8") as f:
            marker = json.load(f)
    except (OSError, ValueError):
        raise ValueError("refusing to replace a folder this installer did not create: %s" % target)
    if marker.get("identity") != IDENTITY or not isinstance(marker.get("files"), dict):
        raise ValueError("unrecognised marker in %s" % target)
    return marker


def install_copy(source: str, target: str, check: bool, force: bool) -> bool:
    expected = inventory(source)
    exists = os.path.isdir(target)
    previous = read_marker(target) if exists else None
    actual = inventory(target) if exists else {}
    if check:
        ok = previous is not None and actual == expected
        print("%s %s" % ("OK      " if ok else "STALE   ", target))
        return ok
    if previous is not None and actual != previous["files"] and not force:
        raise ValueError("files in %s were edited by hand. Move the edits to the skill's own folder, "
                         "or pass --force to discard them" % target)
    if previous is not None and actual == expected:
        print("UNCHANGED %s" % target)
        return True
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    staged = tempfile.mkdtemp(prefix=".%s-stage-" % NAME, dir=parent)
    backup = None
    try:
        for rel in expected:
            dest = os.path.join(staged, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(os.path.join(source, rel.replace("/", os.sep)), dest)
        with open(os.path.join(staged, MARKER), "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"identity": IDENTITY, "files": expected}, indent=2, sort_keys=True) + "\n")
        if exists:
            backup = target + ".old-%d" % os.getpid()
            os.replace(target, backup)
        try:
            os.replace(staged, target)
        except OSError:
            if backup is not None:
                os.replace(backup, target)
                backup = None
            raise
        print("INSTALLED %s" % target)
        return True
    finally:
        if os.path.isdir(staged):
            shutil.rmtree(staged, ignore_errors=True)
        if backup is not None and os.path.isdir(backup):
            shutil.rmtree(backup, ignore_errors=True)


def install_instructions(source: str, project: str, check: bool) -> bool:
    src = os.path.join(source, "copilot", INSTRUCTIONS)
    dest = os.path.join(project, ".github", "instructions", INSTRUCTIONS)
    same = os.path.isfile(dest) and common.read_bytes(dest) == common.read_bytes(src)
    if check:
        print("%s %s" % ("OK      " if same else "STALE   ", dest))
        return same
    if not same:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(src, dest)
        print("INSTALLED %s" % dest)
    else:
        print("UNCHANGED %s" % dest)
    return True


def seal() -> int:
    files = {rel: common.sha256_hex(common.read_bytes(os.path.join(common.ASSETS_DIR, rel))) for rel in common.INTEGRITY_FILES}
    note = "SHA-256 of the sealed assets. Regenerate only for a deliberate change: python scripts/install.py --seal"
    common.write_text(common.INTEGRITY_PATH, json.dumps({"note": note, "files": files}, indent=2, sort_keys=True) + "\n")
    print("SEALED %s" % common.INTEGRITY_PATH)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Install the board-dashboard skill for Claude Code and GitHub Copilot.")
    parser.add_argument("--project", help="project folder to install into")
    parser.add_argument("--user", action="store_true", help="install for the current user")
    parser.add_argument("--check", action="store_true", help="report drift without changing anything")
    parser.add_argument("--force", action="store_true", help="discard hand edits in a managed copy")
    parser.add_argument("--seal", action="store_true", help="re-seal assets/integrity.json")
    parser.add_argument("--home", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    source = common.SKILL_DIR
    if args.seal:
        return seal()
    if not args.project and not args.user:
        parser.error("say where: --project <folder> or --user")
    try:
        results = []
        if args.project:
            project = os.path.abspath(args.project)
            if not os.path.isdir(project):
                raise ValueError("project folder not found: %s" % project)
            for agent in (".github", ".claude"):
                results.append(install_copy(source, os.path.join(project, agent, "skills", NAME), args.check, args.force))
            results.append(install_instructions(source, project, args.check))
        if args.user:
            home = os.path.abspath(args.home) if args.home else os.path.expanduser("~")
            for agent in (".copilot", ".claude"):
                results.append(install_copy(source, os.path.join(home, agent, "skills", NAME), args.check, args.force))
        return 0 if all(results) else 1
    except (OSError, ValueError) as exc:
        print("install: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
