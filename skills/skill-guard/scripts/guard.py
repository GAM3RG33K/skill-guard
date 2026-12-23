#!/usr/bin/env python3
"""Skill Guard host integration. Invoke with python3 -I -S -B guard.py ..."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guardcore.artifacts import Refused, acquire, canonical
from guardcore import release
from guardcore.store import Registry, open_state
from guardcore.targets import ROOTS


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--state", type=Path, default=Path.home() / ".skill-guard")
    commands = p.add_subparsers(dest="action", required=True)
    get = commands.add_parser("stage", help="Freeze a folder, ZIP or pinned gh:owner/repo@sha")
    get.add_argument("source")
    get.add_argument("--intent", required=True)
    get.add_argument("--subdir", default="", help="Exact relative folder inside the archive")
    get.add_argument("--agent", choices=sorted(ROOTS), action="append", default=[])
    scope = get.add_mutually_exclusive_group()
    scope.add_argument("--global", dest="user_scope", action="store_true")
    scope.add_argument("--project", type=Path)
    for name, help_text in [
        ("packet", "Print untrusted text for a restricted reviewer"),
        ("review", "Read a complete host review as JSON on stdin"),
        ("repair", "Read replacement text by path as JSON on stdin"),
        ("publish", "Install reviewed bytes at the approved targets"),
    ]:
        child = commands.add_parser(name, help=help_text)
        child.add_argument("id")
        if name == "publish":
            child.add_argument("--digest", required=True)
    log = commands.add_parser("history", help="List local audit events")
    log.add_argument("--id")
    commands.add_parser("update-check", help="Compare this copy with the public release list")
    commands.add_parser("verify", help="Verify managed installations against receipts")
    inventory = commands.add_parser(
        "inventory", help="Observe existing skills without trusting them"
    )
    inventory.add_argument("--project", type=Path)
    inventory.add_argument("--summary", action="store_true", help="Leave out findings and paths")
    inventory.add_argument(
        "--time-limit",
        type=float,
        default=75,
        metavar="SECONDS",
        help="Stop after this time. The same command then continues where it stopped",
    )
    inventory.add_argument("--root", type=Path, action="append", default=[])
    return p


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Refused("Duplicate JSON key")
    return obj


def read_input(limit):
    data = sys.stdin.buffer.read(limit + 1)
    if len(data) > limit:
        raise Refused("Input exceeds size limit")
    return json.loads(data.decode(), object_pairs_hook=unique)


def dispatch(args, reg, acquired):
    action = args.action
    if action == "stage":
        return reg.stage(*acquired, args.intent, args.project, args.agent)
    if action == "inventory":
        return reg.inventory(args.project, args.root, args.summary, args.time_limit)
    if action == "verify":
        return reg.verify()
    if action == "history":
        return reg.history(args.id)
    if action == "review":
        return reg.review(args.id, read_input(32_768))
    if action == "repair":
        return reg.repair(args.id, read_input(8_388_608))
    if action == "packet":
        return reg.packet(args.id)
    if action == "publish":
        return reg.publish(args.id, args.digest)
    raise Refused("Unknown operation")


def run(args):
    if args.action == "update-check":
        return release.check()  # Needs no local state and changes nothing.
    acquired = None
    if args.action == "stage":
        if bool(args.agent) != bool(args.project or args.user_scope):
            raise Refused("Specify --agent with --project or --global, or neither for review only")
        acquired = acquire(args.source, args.subdir)
    db = open_state(args.state)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            result = dispatch(args, Registry(db), acquired)
    finally:
        db.close()
    if args.action == "verify" and any(r["status"] != "intact" for r in result["results"]):
        result["error"] = "Managed files changed or could not be verified"
    return result


def main():
    os.umask(0o077)
    try:
        result = run(parser().parse_args())
    except (UnicodeError, json.JSONDecodeError):
        result = {"error": "Invalid UTF-8 or malformed JSON. Content withheld."}
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        zipfile.BadZipFile,
        zlib.error,
        NotImplementedError,
        RecursionError,
        EOFError,
    ) as exc:
        result = {
            "error": str(exc)
            if isinstance(exc, Refused)
            else f"{type(exc).__name__}: cannot safely complete request"
        }
    print(canonical(result))
    return 2 if "error" in result or result.get("status") in ("held", "blocked") else 0


if __name__ == "__main__":
    raise SystemExit(main())
