"""Bounded acquisition. Candidates remain inert data, never extracted or imported."""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
import urllib.request
import zipfile

FILE_LIMIT = 1_048_576
TOTAL_LIMIT = 4 * FILE_LIMIT
ARCHIVE_LIMIT = 16 * FILE_LIMIT
MAX_FILES = 512
WALK_LIMIT = 20_000
HASH_LIMIT = 64 * FILE_LIMIT
GH = re.compile(r"gh:([a-zA-Z0-9_-]{1,100})/([a-zA-Z0-9_][a-zA-Z0-9._-]{0,99})@([0-9a-f]{40})")


# Windows has no executable bit. Recording none keeps digests stable on that computer.
WINDOWS = os.name == "nt"
NAME_SURROGATE = 0x20000000


class Refused(ValueError):
    """A user-facing, fail-closed intake or policy error."""


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def redirects(info):
    """True for symlinks, and for Windows junctions, which is_symlink() does not report."""
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_reparse_tag", 0) & NAME_SURROGATE
    )


def redirected(path):
    try:
        return redirects(os.lstat(path))
    except FileNotFoundError:
        return False


def path_check(name):
    parts = name.split("/")
    if (
        not name
        or len(name.encode()) > 1024
        or len(parts) > 32
        or any(unicodedata.category(c).startswith("C") for c in name)
    ):
        raise Refused("Unsafe filename or path depth")
    for part in parts:
        if (
            part in ("", ".", "..")
            or part.endswith((".", " "))
            or len(part.encode()) > 240
            or re.search(r'[\\:*?"<>|]', part)
            or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part)
        ):
            raise Refused("Unsafe relative path")
        if part.casefold() in (".git", ".hg", ".svn"):
            raise Refused("Select a skill subtree without version-control metadata")


def as_text(data, name):
    try:
        if b"\0" not in data:
            return data.decode()
    except UnicodeDecodeError:
        pass
    raise Refused(f"Only UTF-8 text files can be reviewed: {name}")


def validate(files):
    if not files or len(files) > MAX_FILES:
        raise Refused("Empty or too many files")
    total, seen = 0, {}
    for name, item in files.items():
        path_check(name)
        chunks = name.split("/")
        for i in range(1, len(chunks) + 1):
            path = "/".join(chunks[:i])
            key = unicodedata.normalize("NFC", path).casefold()
            if seen.setdefault(key, path) != path or (path != name and path in files):
                raise Refused("Ambiguous, colliding or overlapping filenames")
        data = item["text"].encode()
        total += len(data)
        if len(data) > FILE_LIMIT or total > TOTAL_LIMIT:
            raise Refused("Content exceeds size limit")
        if b"\0" in data:
            raise Refused("Binary files cannot be reviewed in MVP0")
    return files


def manifest(files):
    validate(files)
    rows = [
        {
            "path": name,
            "sha256": sha(f["text"].encode()),
            "size": len(f["text"].encode()),
            "executable": f["executable"],
        }
        for name, f in sorted(files.items())
    ]
    return rows, sha(b"skill-guard:tree:1\0" + canonical(rows).encode())


def read_folder(root, *, source_checkout=False):
    """Use directory descriptors so nested symlink changes cannot redirect a read."""
    if not {os.open, os.stat} <= os.supports_dir_fd or os.scandir not in os.supports_fd:
        return read_folder_by_path(root, source_checkout=source_checkout)
    files = {}
    total = entries = 0
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

    def visit(fd, prefix):
        nonlocal total, entries
        try:
            with os.scandir(fd) as children:
                for child in children:
                    entries += 1
                    if entries > MAX_FILES * 2:
                        raise Refused("Too many directory entries")
                    name = prefix + child.name
                    if (
                        source_checkout
                        and not prefix
                        and child.name == ".git"
                        and child.is_dir(follow_symlinks=False)
                    ):
                        continue
                    path_check(name)
                    info = child.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        visit(os.open(child.name, flags | os.O_DIRECTORY, dir_fd=fd), name + "/")
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise Refused(f"Links and special files are not supported: {name}")
                    if info.st_size > FILE_LIMIT or len(files) >= MAX_FILES:
                        raise Refused("Too many files or oversized file")
                    with os.fdopen(os.open(child.name, flags, dir_fd=fd), "rb") as stream:
                        current = os.fstat(stream.fileno())
                        if not os.path.samestat(info, current) or current.st_nlink != 1:
                            raise Refused("Source changed while reading")
                        data = stream.read(FILE_LIMIT + 1)
                    total += len(data)
                    if len(data) > FILE_LIMIT or total > TOTAL_LIMIT:
                        raise Refused("Skill exceeds size limit")
                    files[name] = {
                        "text": as_text(data, name),
                        "executable": bool(current.st_mode & 0o111),
                    }
        finally:
            os.close(fd)

    visit(os.open(root, flags | os.O_DIRECTORY), "")
    return validate(files)


def read_folder_by_path(root, *, source_checkout=False):
    """The same limits for systems without directory descriptors, such as Windows.

    Every folder is checked again after its files are read, so a swapped folder is refused.
    """
    files = {}
    total = entries = 0
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)

    def visit(folder, prefix):
        nonlocal total, entries
        before = os.lstat(folder)
        if redirects(before) or not stat.S_ISDIR(before.st_mode):
            raise Refused("Links and special files are not supported")
        for child in sorted(os.listdir(folder)):
            entries += 1
            if entries > MAX_FILES * 2:
                raise Refused("Too many directory entries")
            name, path = prefix + child, os.path.join(folder, child)
            info = os.lstat(path)
            plain_folder = stat.S_ISDIR(info.st_mode) and not redirects(info)
            if source_checkout and not prefix and child == ".git" and plain_folder:
                continue
            path_check(name)
            if plain_folder:
                visit(path, name + "/")
                continue
            if redirects(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise Refused(f"Links and special files are not supported: {name}")
            if info.st_size > FILE_LIMIT or len(files) >= MAX_FILES:
                raise Refused("Too many files or oversized file")
            with os.fdopen(os.open(path, flags), "rb") as stream:
                current = os.fstat(stream.fileno())
                if not os.path.samestat(info, current) or current.st_nlink != 1:
                    raise Refused("Source changed while reading")
                data = stream.read(FILE_LIMIT + 1)
            total += len(data)
            if len(data) > FILE_LIMIT or total > TOTAL_LIMIT:
                raise Refused("Skill exceeds size limit")
            files[name] = {
                "text": as_text(data, name),
                "executable": not WINDOWS and bool(current.st_mode & 0o111),
            }
        after = os.lstat(folder)
        if redirects(after) or not os.path.samestat(before, after):
            raise Refused("Source changed while reading")

    visit(os.fspath(root), "")
    return validate(files)


def survey(root, stop=None):
    """Read an installed skill for inventory. Never refuse the whole folder for one file.

    Returns the text files, the content digest and every item that was not inspected.
    The digest equals the strict one only when nothing was left out.
    """
    files, rows, skipped = {}, [], []
    total = hashed = entries = 0
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)

    def skip(name, reason, **extra):
        skipped.append(dict(path=name, reason=reason, **extra))

    # Nearest files first and bundled packages last, so padding cannot push out SKILL.md.
    queue, later = [(os.fspath(root), "")], []
    while queue or later:
        folder, prefix = queue.pop(0) if queue else later.pop(0)
        try:
            children = sorted(os.listdir(folder), key=lambda c: (c != "SKILL.md", c))
        except OSError:
            skip(prefix or ".", "unreadable")
            continue
        for child in children:
            if stop and stop():
                raise Refused("Stopped at the time limit")
            entries += 1
            if entries > WALK_LIMIT:
                skip(prefix or ".", "skill_limit")
                queue, later = [], []
                break
            name, path = prefix + child, os.path.join(folder, child)
            try:
                info = os.lstat(path)
                if redirects(info):
                    if name != "SKILL.md":
                        skip(name, "link")
                        continue
                    # Agents load this file through the link, so scan it. It stays reported as a link.
                    path = os.path.realpath(path)
                    info = os.lstat(path)
                    skip(name, "link", target=path)
                if child.casefold() in (".git", ".hg", ".svn"):
                    skip(name, "version_control")
                    continue
                path_check(name)
                if stat.S_ISDIR(info.st_mode):
                    (later if child == "node_modules" else queue).append((path, name + "/"))
                    continue
                if not stat.S_ISREG(info.st_mode):
                    skip(name, "special_file")
                    continue
                if hashed + info.st_size > HASH_LIMIT:
                    skip(name, "skill_limit", size=info.st_size)
                    continue
                with os.fdopen(os.open(path, flags), "rb") as stream:
                    if not os.path.samestat(info, os.fstat(stream.fileno())):
                        skip(name, "changed_while_reading")
                        continue
                    data = stream.read(FILE_LIMIT + 1)
                    size, digest = len(data), hashlib.sha256(data)
                    while size > FILE_LIMIT and size <= info.st_size:
                        more = stream.read(FILE_LIMIT)
                        if not more:
                            break
                        size += len(more)
                        digest.update(more)
            except Refused:
                skip(prefix or ".", "unsafe_name")
                continue
            except OSError:
                skip(name, "unreadable")
                continue
            hashed += size
            run = not WINDOWS and bool(info.st_mode & 0o111)
            rows.append(dict(path=name, sha256=digest.hexdigest(), size=size, executable=run))
            if size > FILE_LIMIT:
                skip(name, "binary_file" if b"\0" in data else "file_too_large")
                continue
            try:
                text = as_text(data, name)
            except Refused:
                skip(name, "binary_file")
                continue
            if len(files) >= MAX_FILES or total + len(data) > TOTAL_LIMIT:
                skip(name, "skill_limit")
            else:
                total += len(data)
                files[name] = {"text": text, "executable": run}
    if not skipped:
        try:
            return files, manifest(files)[1], skipped
        except Refused:
            skip(".", "unsafe_name")
    record = canonical([sorted(rows, key=lambda r: r["path"]), skipped])
    return files, sha(b"skill-guard:partial:1\0" + record.encode()), skipped


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise Refused("Remote redirects are disabled")


def get_https(url, limit, timeout=15):
    """Read at most one byte over the limit so the caller can refuse it."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(url, timeout=timeout) as resp:
        if resp.status != 200 or resp.geturl() != url:
            raise Refused("Unexpected GitHub response")
        return resp.read(limit + 1)


def fetch_github(match):
    owner, repo, revision = match.groups()
    return get_https(f"https://codeload.github.com/{owner}/{repo}/zip/{revision}", ARCHIVE_LIMIT)


def unpack(raw, subdir, github=False):
    if len(raw) > ARCHIVE_LIMIT:
        raise Refused("Archive too large")
    files, seen, total = {}, set(), 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if not members or len(members) > 8192:
            raise Refused("Invalid archive entry count")
        prefix = ""
        if github:
            wrapper = members[0].filename.split("/")[0]
            path_check(wrapper)
            prefix = wrapper + "/"
        if subdir:
            prefix += subdir + "/"
        for member in members:
            name = member.filename
            if member.orig_filename != name:
                raise Refused("Ambiguous archive path")
            if not name.startswith(prefix) or name == prefix:
                continue
            rel = name[len(prefix) :]
            path_check(rel[:-1] if member.is_dir() else rel)
            mode = member.external_attr >> 16
            if member.is_dir() and stat.S_IFMT(mode) in (0, stat.S_IFDIR):
                continue
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG) or member.flag_bits & 1:
                raise Refused("Links, special and encrypted files are unsupported")
            if member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Refused("Unsupported archive compression")
            total += member.file_size
            if (
                rel in seen
                or len(seen) >= MAX_FILES
                or member.file_size > FILE_LIMIT
                or total > TOTAL_LIMIT
            ):
                raise Refused("Duplicate or oversized archive entry")
            seen.add(rel)
            data = archive.read(member)
            files[rel] = {"text": as_text(data, rel), "executable": not WINDOWS and bool(mode & 0o111)}
    return validate(files)


def acquire(source, subdir):
    if subdir:
        path_check(subdir)
    remote = GH.fullmatch(source)
    if remote:
        raw = fetch_github(remote)
        provenance = {"source": source, "revision": remote.group(3)}
    else:
        if source.startswith("gh:") or "://" in source:
            raise Refused("Use a local path or gh:owner/repository@40-lowercase-hex-commit")
        path = Path(source).expanduser()
        if redirected(path):
            raise Refused("Select a real source directory or ZIP")
        path = path.resolve(strict=True)
        provenance = {"source": str(path)}
        if path.is_dir():
            if subdir:
                raise Refused("Select the exact skill folder for local directories")
            return read_folder(path, source_checkout=True), provenance
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise Refused("Expected a local directory or ZIP file")
        with path.open("rb") as stream:
            raw = stream.read(ARCHIVE_LIMIT + 1)
    provenance.update(archive_sha256=sha(raw), subdir=subdir)
    return unpack(raw, subdir, bool(remote)), provenance
