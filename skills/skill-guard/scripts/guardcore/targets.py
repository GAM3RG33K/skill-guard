"""Conventional skill roots, inventory and exclusive publication."""

import ctypes
import errno
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time

from .artifacts import WINDOWS, Refused, manifest, read_folder, redirected

# Additional client-specific roots can be inspected without granting write access.
ROOTS = {
    "shared": (".agents/skills", ".agents/skills"),
    "codex": (".codex/skills", ".agents/skills"),
    "claude": (".claude/skills", ".claude/skills"),
    "opencode": (".config/opencode/skills", ".opencode/skills"),
    "gemini": (".gemini/skills", ".gemini/skills"),
    "copilot": (".copilot/skills", ".github/skills"),
    "cursor": (".cursor/skills", ".cursor/skills"),
}
EXTRA = (".opencode/skill", ".opencode/skills", ".gemini/config/skills", ".config/codex/skills")
# Installed copies of plugins and extensions. Some may be old versions or turned off.
PLUGINS = (
    ".claude/plugins/cache",
    ".claude/plugins/synced",
    ".codex/plugins",
    ".copilot/installed-plugins",
    ".cursor/plugins",
    ".gemini/extensions",
)
CATALOGS = (".claude/plugins/marketplaces",)
PLUGIN_ENTRIES = 50_000


def scope(project):
    base = Path(project).expanduser() if project else Path.home()
    if not base.is_dir() or redirected(base):
        raise Refused("Scope must be a real existing directory")
    return base.resolve(strict=True)


def destinations(base, project, agents, name):
    result = {}
    for agent in agents:
        root = base / ROOTS[agent][int(project)]
        check_root(base, root)
        result.setdefault(str(root / name), []).append(agent)
    return result


def check_root(base, root):
    node = base
    for part in root.relative_to(base).parts:
        node = node / part
        if redirected(node) or (node.exists() and not node.is_dir()):
            raise Refused("Redirected or invalid destination root")
    if redirected(base) or base.resolve(strict=True) != base:
        raise Refused("Scope root changed")


def plugin_skills(root):
    """Find skill folders in a plugin store. Returns them and whether the search finished."""
    found, queue, entries = [], [(str(root), 0)], 0
    while queue:
        folder, depth = queue.pop()
        try:
            with os.scandir(folder) as listing:
                children = sorted(listing, key=lambda c: c.name)
            if depth and any(c.name == "SKILL.md" for c in children):
                found.append(Path(folder))
                # A plugin can be one skill at its root and still have a skills folder.
                children = [c for c in children if c.name == "skills"]
            entries += len(children)
            if entries > PLUGIN_ENTRIES or depth > 12:
                return found, False
            queue += [
                (c.path, depth + 1)
                for c in children
                if c.name not in (".git", ".trash", "node_modules")
                and c.is_dir(follow_symlinks=False)
                and not redirected(c.path)
            ]
        except OSError:
            return found, False
    return found, True


def discover_plugins(base):
    """Plugin skills, and the places that inventory could not cover."""
    found, missed = [], []
    for root in (base / p for p in PLUGINS):
        if redirected(root):
            missed.append({"path": str(root), "why": "Linked plugin folder."})
        elif root.is_dir():
            skills, complete = plugin_skills(root)
            found += skills
            if not complete:
                missed.append({"path": str(root), "why": "Too large or partly unreadable."})
    for root in (base / p for p in CATALOGS):
        if root.is_dir():
            missed.append({"path": str(root), "why": "Plugin catalog. Its plugins are not installed."})
    return sorted(found), missed


def discover(project=None, extra=()):
    base = scope(project)
    roots = {base / pair[int(bool(project))] for pair in ROOTS.values()}
    if not project:
        roots.update(base / p for p in EXTRA)
        roots.update(base.glob(".*/skills"))
        roots.update(base.glob(".config/*/skills"))
    roots.update(Path(p).expanduser().absolute() for p in extra)
    for root in sorted(roots):
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if redirected(folder) and not folder.exists():
                yield folder, "broken_link"
            elif folder.is_dir() and (folder / "SKILL.md").is_file():
                yield folder, None


def measure(folder):
    rows, digest = manifest(read_folder(folder))
    return digest, {r["path"]: (r["sha256"], r["executable"]) for r in rows}


def exclusive_rename(src, dst):
    """Never replace an existing path, including an empty directory."""
    if WINDOWS:
        # Windows refuses an existing destination. Scanners can hold new files briefly.
        for wait in (0.1, 0.2, 0.4, 0.8, None):
            try:
                return os.rename(src, dst)
            except PermissionError:
                if wait is None or os.path.lexists(dst):
                    raise
                time.sleep(wait)
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        # Darwin renamex_np, RENAME_EXCL.
        result = libc.renamex_np(os.fsencode(src), os.fsencode(dst), 0x00000004)
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        # AT_FDCWD and RENAME_NOREPLACE.
        result = libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1)
    else:
        return claim_and_rename(src, dst)
    if result:
        code = ctypes.get_errno()
        if code in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP):
            return claim_and_rename(src, dst)  # The kernel or filesystem lacks the call.
        raise OSError(code, "Exclusive publication failed")


def claim_and_rename(src, dst):
    """Portable form. Creating the name fails if it exists, and rename needs it still empty."""
    if stat.S_ISDIR(os.lstat(src).st_mode):
        os.mkdir(dst, 0o700)
        try:
            os.rename(src, dst)
        except OSError:
            os.rmdir(dst)
            raise
    else:
        os.link(src, dst)
        os.unlink(src)


def publish_files(receipt, files):
    """Stage outside discovery roots on the same filesystem. Compensate on failure."""
    base = Path(receipt["base"])
    mapping = destinations(base, receipt["scope"] == "project", receipt["agents"], receipt["name"])
    if not mapping or mapping != receipt["targets"]:
        raise Refused("Target binding changed or audit-only request")
    dests = [Path(p) for p in mapping]
    for target in dests:
        if os.path.lexists(target):
            raise Refused("Destination already exists. No skills were overwritten.")
    installed = []
    try:
        for target in dests:
            check_root(base, target.parent)
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # Private sibling of skills/, never a candidate within skills/.
            tmp = Path(tempfile.mkdtemp(prefix=".sg-", dir=target.parent.parent))
            try:
                for name, item in files.items():
                    out = tmp / name
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with out.open("xb") as f:
                        f.write(item["text"].encode())
                    out.chmod(0o700 if item["executable"] else 0o600)
                if measure(tmp)[0] != receipt["digest"]:
                    raise Refused("Staged files changed")
                check_root(base, target.parent)
                identity = tmp.stat()
                exclusive_rename(tmp, target)
                installed.append((target, identity))
            finally:
                if tmp.exists():
                    shutil.rmtree(tmp)
    except Exception:
        for target, identity in reversed(installed):
            if (
                os.path.lexists(target)
                and os.path.samestat(target.lstat(), identity)
                and measure(target)[0] == receipt["digest"]
            ):
                shutil.rmtree(target)
        raise
