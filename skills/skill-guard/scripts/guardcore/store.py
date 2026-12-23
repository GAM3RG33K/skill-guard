"""Private local history, immutable candidates and host review decisions."""

from datetime import datetime, timezone
import difflib
import json
import os
from pathlib import Path
import sqlite3
import uuid

from .artifacts import WINDOWS, Refused, canonical, sha, read_folder, redirected, manifest
from .policy import analyze
from .targets import check_root, destinations, discover, measure, publish_files, scope


def identity(base):
    stat = base.stat()
    return [stat.st_dev, stat.st_ino]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def diff_files(before, after):
    changes = []
    for path in sorted(set(before) | set(after)):
        a, b = before.get(path), after.get(path)
        if a == b:
            continue
        old = a["text"].splitlines(keepends=True) if a else []
        new = b["text"].splitlines(keepends=True) if b else []
        changes.append(
            {
                "path": path,
                "action": "delete" if b is None else "edit",
                "lines": list(
                    difflib.unified_diff(old, new, fromfile=path, tofile=path if b else "/dev/null")
                ),
            }
        )
    return changes


def private(path):
    """Unix checks the owner and mode. Windows relies on the user profile's permissions."""
    if WINDOWS:
        return path.resolve(strict=True).is_relative_to(Path.home().resolve(strict=True))
    meta = path.stat()
    return meta.st_uid == os.geteuid() and not meta.st_mode & 0o077


def open_state(path):
    path = path.expanduser().absolute()
    if redirected(path) or path == Path.home() or "skills" in path.parts:
        raise Refused("Choose a dedicated private state directory outside skill roots")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not private(path):
        raise Refused(
            "Keep the state directory inside your user profile"
            if WINDOWS
            else "State must be owned by this user and private (0700)"
        )
    db_path = path / "registry.db"
    if redirected(db_path) or (db_path.exists() and db_path.stat().st_nlink != 1):
        raise Refused("Invalid registry link")
    db = sqlite3.connect(db_path, timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS candidates(
            id TEXT PRIMARY KEY, receipt TEXT NOT NULL, files TEXT NOT NULL,
            status TEXT NOT NULL, review TEXT);
        CREATE TABLE IF NOT EXISTS events(
            seq INTEGER PRIMARY KEY, at TEXT NOT NULL, event TEXT NOT NULL,
            id TEXT, detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS installed(
            path TEXT PRIMARY KEY, id TEXT NOT NULL, installed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS file_times(
            path TEXT PRIMARY KEY, mtimes TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS observed(
            path TEXT PRIMARY KEY, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            digest TEXT, physical TEXT);
    """)
    return db


class Registry:
    def __init__(self, db):
        self.db = db

    def log(self, event, cid, **detail):
        self.db.execute(
            "INSERT INTO events(at,event,id,detail) VALUES(?,?,?,?)",
            (now(), event, cid, canonical(detail)),
        )

    def history(self, cid):
        query = "SELECT * FROM events WHERE (? IS NULL OR id=?) ORDER BY seq"
        return {
            "events": [
                dict(row, detail=json.loads(row["detail"]))
                for row in self.db.execute(query, (cid, cid))
            ]
        }

    def stage(self, files, provenance, intent, project, agents, parent=None):
        if not isinstance(intent, str) or not intent.strip() or len(intent) > 2000:
            raise Refused("Provide a short independent task description")
        result = analyze(files)
        base = scope(project)
        agents = sorted(set(agents))
        targets = destinations(base, bool(project), agents, result["name"])
        cid = uuid.uuid4().hex
        result.update(
            id=cid,
            base_id=identity(base),
            parent=parent,
            provenance=provenance,
            intent=intent,
            base=str(base),
            scope="project" if project else "global",
            agents=agents,
            targets=targets,
            staged_at=now(),
        )
        if not agents:
            result.update(base=None, base_id=None, scope="audit")
        result["binding"] = sha(canonical(result).encode())
        self.db.execute(
            "INSERT INTO candidates VALUES(?,?,?,?,NULL)",
            (cid, canonical(result), canonical(files), result["status"]),
        )
        self.log(
            "staged",
            cid,
            name=result["name"],
            digest=result["digest"],
            version=result["version"],
            provenance=provenance,
            status=result["status"],
            targets=targets,
            parent=parent,
            binding=result["binding"],
        )
        return result

    def load(self, cid):
        row = self.db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
        if not row:
            raise Refused("Unknown candidate")
        receipt, files = json.loads(row["receipt"]), json.loads(row["files"])
        binding = receipt.pop("binding")
        if receipt["id"] != cid or sha(canonical(receipt).encode()) != binding:
            raise Refused("Candidate metadata changed")
        receipt["binding"] = binding
        if any(receipt[k] != v for k, v in analyze(files).items()):
            raise Refused("Snapshot or policy changed. Stage again.")
        return receipt, files, row

    def packet(self, cid):
        receipt, files, row = self.load(cid)
        # Keep personal paths and local provenance out of model input.
        fields = (
            "id",
            "digest",
            "agents",
            "scope",
            "intent",
            "manifest",
            "findings",
            "name",
            "version",
        )
        return dict(
            {k: receipt[k] for k in fields},
            status=row["status"],
            files={p: f["text"] for p, f in files.items()},
        )

    def repair(self, cid, edits):
        old, files, _ = self.load(cid)
        if not isinstance(edits, dict) or not edits or not set(edits) <= set(files):
            raise Refused("Provide edits to existing relative filenames only")
        changed = files.copy()
        for path, text in edits.items():
            if text is None:
                del changed[path]
            elif isinstance(text, str):
                changed[path] = dict(files[path], text=text)
            else:
                raise Refused("Each replacement must be full text or null")
        if files == changed:
            raise Refused("Repair is unchanged")
        project = old["base"] if old["scope"] == "project" else None
        if old["agents"] and (
            scope(project) != Path(old["base"]) or identity(scope(project)) != old["base_id"]
        ):
            raise Refused("Original scope changed")
        new = self.stage(
            changed,
            {"source": "local-fork", "parent_digest": old["digest"]},
            old["intent"],
            project,
            old["agents"],
            parent=cid,
        )
        return dict(new, diff=diff_files(files, changed))

    def review(self, cid, report):
        receipt, _, row = self.load(cid)
        if row["status"] != "review_required":
            raise Refused("Candidate is blocked, already reviewed or installed")
        passed = self.passes(cid, receipt, report)
        status = "reviewed" if passed else "held"
        self.db.execute(
            "UPDATE candidates SET status=?, review=? WHERE id=?", (status, canonical(report), cid)
        )
        self.log("reviewed", cid, status=status, review=report)
        answer = {
            "id": cid,
            "status": status,
            "digest": receipt["digest"],
            "targets": receipt["targets"],
        }
        if not passed:
            answer["error"] = "Reviewer did not clear this candidate. Repair or stage again."
        return answer

    @staticmethod
    def passes(cid, receipt, report):
        fields = {"id", "digest", "verdict", "coverage", "fit", "summary", "risks"}
        if (
            not isinstance(report, dict)
            or set(report) != fields
            or report["id"] != cid
            or report["digest"] != receipt["digest"]
        ):
            raise Refused("Review schema, request ID or digest mismatch")
        if (
            report["verdict"] not in ("pass", "hold", "block")
            or report["coverage"] not in ("complete", "partial")
            or report["fit"] not in ("matches", "conflicts", "unresolved")
            or not isinstance(report["risks"], list)
            or not all(isinstance(x, str) and x.strip() for x in report["risks"])
            or not isinstance(report["summary"], str)
            or not report["summary"].strip()
        ):
            raise Refused("Invalid reviewer response")
        return (
            report["verdict"] == "pass"
            and report["fit"] == "matches"
            and report["coverage"] == "complete"
            and not report["risks"]
        )

    def publish(self, cid, digest):
        receipt, files, row = self.load(cid)
        if (
            row["status"] != "reviewed"
            or receipt["status"] != "review_required"
            or digest != receipt["digest"]
            or not row["review"]
            or not self.passes(cid, receipt, json.loads(row["review"]))
        ):
            raise Refused("A complete passing review and the exact approved digest are required")
        if not receipt["targets"]:
            raise Refused("Audit-only candidate. Restage with an explicit scope and client.")
        if identity(Path(receipt["base"])) != receipt["base_id"]:
            raise Refused("Original scope directory replaced")
        if receipt["scope"] == "global" and str(scope(None)) != receipt["base"]:
            raise Refused("Home directory changed")
        for target in receipt["targets"]:
            if self.db.execute("SELECT 1 FROM installed WHERE path=?", (target,)).fetchone():
                raise Refused("A managed binding already exists here")
        publish_files(receipt, files)
        at = now()
        for target in receipt["targets"]:
            mtimes = {p: (Path(target) / p).stat().st_mtime_ns for p in files}
            self.db.execute("INSERT INTO file_times VALUES(?,?)", (target, canonical(mtimes)))
        self.db.executemany(
            "INSERT INTO installed VALUES(?,?,?)", [(p, cid, at) for p in receipt["targets"]]
        )
        self.db.execute("UPDATE candidates SET status='installed' WHERE id=?", (cid,))
        self.log("installed", cid, digest=digest, targets=receipt["targets"])
        return {
            "id": cid,
            "status": "installed",
            "targets": receipt["targets"],
            "installed_at": at,
            "digest": digest,
        }

    def verify(self):
        results = []
        for link in self.db.execute("SELECT * FROM installed ORDER BY path"):
            receipt, _, _ = self.load(link["id"])
            dest = Path(link["path"])
            item = dict(link, name=receipt["name"], expected=receipt["digest"])
            try:
                base = Path(receipt["base"])
                if identity(base) != receipt["base_id"]:
                    raise Refused("Scope replaced")
                check_root(base, dest)
                digest, measured = measure(dest)
                expected = {r["path"]: (r["sha256"], r["executable"]) for r in receipt["manifest"]}
                delta = [
                    p
                    for p in sorted(set(expected) | set(measured))
                    if expected.get(p) != measured.get(p)
                ]
                at_install = self.db.execute(
                    "SELECT mtimes FROM file_times WHERE path=?", (str(dest),)
                ).fetchone()
                times = json.loads(at_install["mtimes"])
                item["timestamp_changes"] = sorted(
                    p
                    for p in measured
                    if p in expected and (dest / p).stat().st_mtime_ns != times.get(p)
                )
                item.update(
                    status="intact" if digest == receipt["digest"] else "modified",
                    digest=digest,
                    changed=delta,
                )
            except FileNotFoundError:
                item.update(status="missing")
            except (OSError, ValueError):
                item.update(status="unverifiable")
            results.append(item)
            self.log("verified", link["id"], **{k: v for k, v in item.items() if k != "id"})
        return {"results": results}

    def inventory(self, project, roots):
        results = []
        for path, problem in discover(project, roots):
            at = now()
            physical, digest, version, findings = None, None, None, []
            link = self.db.execute("SELECT * FROM installed WHERE path=?", (str(path),)).fetchone()
            try:
                if not problem:
                    physical = str(path.resolve(strict=True))
                    # Do not chase an arbitrary skill symlink into an unrelated directory.
                    if redirected(path) or str(path) != physical:
                        problem = "alias"
                    else:
                        files = read_folder(path)
                        digest = manifest(files)[1]
                        scan = analyze(files)
                        version, findings = scan["version"], scan["findings"]
            except (OSError, RuntimeError, ValueError):
                problem = "unverifiable"
            old = self.db.execute("SELECT * FROM observed WHERE path=?", (str(path),)).fetchone()
            first = old["first_seen"] if old else at
            changed = bool(old and (old["digest"], old["physical"]) != (digest, physical))
            if not old or changed:
                self.log(
                    "observation",
                    link["id"] if link else None,
                    path=str(path),
                    digest=digest,
                    physical=physical,
                    version=version,
                )
            self.db.execute(
                "INSERT OR REPLACE INTO observed VALUES(?,?,?,?,?)",
                (str(path), first, at, digest, physical),
            )
            status = "unmanaged"
            if link:
                receipt, _, _ = self.load(link["id"])
                status = "intact" if receipt["digest"] == digest else "modified"
            results.append(
                dict(
                    path=str(path),
                    physical=physical,
                    first_seen=first,
                    installed_at=link["installed_at"] if link else None,
                    digest=digest,
                    version=version,
                    status=problem or status,
                    changed_since_last_seen=changed,
                    findings=findings,
                )
            )
        return {"skills": results}
