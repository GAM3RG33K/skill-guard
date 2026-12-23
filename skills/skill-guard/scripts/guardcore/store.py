"""Private local history, immutable candidates and host review decisions."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import difflib
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import uuid

from .artifacts import WINDOWS, Refused, canonical, manifest, redirected, sha, survey
from . import policy
from .policy import analyze, examine, finding, worst
from .targets import (
    check_root,
    destinations,
    discover,
    discover_plugins,
    measure,
    publish_files,
    scope,
)


# Saved results are valid only for the exact rules that produced them.
RULES = sha(Path(policy.__file__).read_bytes() + b"report:2")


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


def setup_digest():
    """The Skill Guard digest recorded by the newest global setup."""
    rows = []
    for path in (Path.home() / ".skill-guard").glob("setup-*/receipt.json"):
        try:
            if not redirected(path) and path.stat().st_size < 1_000_000:
                row = json.loads(path.read_text(encoding="utf-8"))
                rows.append((row["at"], row["digest"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return max(rows)[1] if rows else None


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
        CREATE TABLE IF NOT EXISTS scans(
            digest TEXT NOT NULL, rules TEXT NOT NULL, result TEXT NOT NULL,
            PRIMARY KEY(digest, rules));
        CREATE TABLE IF NOT EXISTS unfinished(
            scope TEXT NOT NULL, path TEXT NOT NULL, at TEXT NOT NULL, place TEXT NOT NULL,
            digest TEXT NOT NULL, PRIMARY KEY(scope, path));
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

    def load(self, cid, current=True):
        """Installed copies keep their receipt when a later version changes the rules."""
        row = self.db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
        if not row:
            raise Refused("Unknown candidate")
        receipt, files = json.loads(row["receipt"]), json.loads(row["files"])
        binding = receipt.pop("binding")
        if receipt["id"] != cid or sha(canonical(receipt).encode()) != binding:
            raise Refused("Candidate metadata changed")
        receipt["binding"] = binding
        if manifest(files)[1] != receipt["digest"]:
            raise Refused("Snapshot changed. Stage again.")
        if current and any(receipt[k] != v for k, v in analyze(files).items()):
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
            receipt, _, _ = self.load(link["id"], current=False)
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
        if not results:
            return {"results": [], "message": "No managed skills. Nothing was verified."}
        intact = sum(r["status"] == "intact" for r in results)
        return {"results": results, "message": f"{intact} of {len(results)} managed copies are intact."}

    def inventory(self, project, roots, brief=False, limit=None):
        """Stop at the time limit and keep the progress, so that a second call can continue."""
        begin = saved = time.monotonic()
        places = [(path, problem, "skill folder") for path, problem in discover(project, roots)]
        if project:
            missed = [{"path": "~", "why": "Only this project was checked."}]
        else:
            plugins, missed = discover_plugins(scope(None))
            places += [(path, None, "plugin") for path in plugins]
        missed.append(
            {
                "path": None,
                "why": "Skills from an online account, an organization, a custom plugin folder"
                " or another project.",
            }
        )
        own = setup_digest()
        groups, reports, broken = {}, {}, []
        key = canonical([str(project or ""), sorted(map(str, roots))])
        done = self.unfinished(key, reports)
        left = [p for p in places if str(p[0]) not in done]
        ahead = ReadAhead([path for path, problem, _ in left if not problem])
        rows, checked = [done[str(p[0])] for p in places if str(p[0]) in done], 0
        try:
            for path, problem, source in left:
                clock = time.monotonic()
                if limit is not None and checked and clock - begin >= limit:
                    break
                if clock - saved > 5:
                    saved = clock
                    self.db.commit()
                    self.db.execute("BEGIN IMMEDIATE")
                    print(f"Checked {len(rows)} of {len(places)} places", file=sys.stderr, flush=True)
                place, digest, report = self.observe(path, problem, source, own, ahead, reports)
                checked += 1
                rows.append((place, digest, report))
                if digest:
                    self.db.execute(
                        "INSERT OR REPLACE INTO unfinished VALUES(?,?,?,?,?)",
                        (key, str(path), now(), canonical(place), digest),
                    )
        finally:
            ahead.close()
        waiting = len(places) - len(rows)
        if not waiting:
            self.db.execute("DELETE FROM unfinished WHERE scope=?", (key,))
        for place, digest, report in rows:
            path, report = Path(place["path"]), report or judge(reports[digest], digest, own)
            if place["status"] == "broken_link":
                broken.append(str(path))
                continue
            group = digest or str(path)
            if group not in groups:
                fields = {k: v for k, v in report.items() if k != "reserved"}
                groups[group] = dict(fields, name=path.name, locations=[])
            groups[group]["locations"].append(place)
        skills = sorted(groups.values(), key=lambda g: (ORDER.index(g["result"]), g["name"]))
        result = {"summary": summarize(skills, broken, waiting), "not_covered": missed}
        if brief:
            attention = ("blocked", "partial", "not_scanned")
            result["attention"] = [shorten(g) for g in skills if g["result"] in attention]
            result["review"] = [g["name"] for g in skills if g["result"] == "review"]
        else:
            result.update(skills=skills, broken_links=broken)
        return result

    def unfinished(self, key, reports):
        """Places that an interrupted run of the same inventory checked a moment ago."""
        after = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat(timespec="microseconds")
        self.db.execute("DELETE FROM unfinished WHERE at<?", (after.replace("+00:00", "Z"),))
        done = {}
        for row in self.db.execute("SELECT * FROM unfinished WHERE scope=?", (key,)).fetchall():
            if row["digest"] not in reports:
                report = self.saved(row["digest"])
                if not report:
                    continue
                reports[row["digest"]] = report
            done[row["path"]] = (json.loads(row["place"]), row["digest"], None)
        return done

    def saved(self, digest):
        row = self.db.execute(
            "SELECT result FROM scans WHERE digest=? AND rules=?", (digest, RULES)
        ).fetchone()
        return json.loads(row["result"]) if row else None

    def described(self, files, digest, skipped):
        """Scan each content once. A changed file or changed rule gives a new key."""
        report = self.saved(digest)
        if not report:
            report = describe(files, digest, skipped)
            self.db.execute("DELETE FROM scans WHERE rules<>?", (RULES,))
            self.db.execute("INSERT INTO scans VALUES(?,?,?)", (digest, RULES, canonical(report)))
        return report

    def observe(self, path, problem, source, own, ahead, reports):
        """Record one location. Identical content is scanned once."""
        at, physical, report = now(), None, unread(problem)
        link = self.db.execute("SELECT * FROM installed WHERE path=?", (str(path),)).fetchone()
        try:
            if not problem:
                physical, digest, content = ahead.read(path)
                # Agents load linked skills too, so read the folder that the link names.
                if redirected(path) or str(path) != physical:
                    problem = "alias"
                if digest not in reports:
                    files, skipped = content
                    reports[digest] = self.described(files, digest, skipped)
                report = judge(reports[digest], digest, own)
        except (OSError, RuntimeError, ValueError):
            problem, report = "unreadable", unread("unreadable")
        digest = report["digest"]
        old = self.db.execute("SELECT * FROM observed WHERE path=?", (str(path),)).fetchone()
        first = old["first_seen"] if old else at
        # Older versions recorded no digest for skills they could not read.
        changed = bool(
            old
            and (old["physical"] != physical or (old["digest"] is not None and old["digest"] != digest))
        )
        if not old or changed:
            self.log(
                "observation",
                link["id"] if link else None,
                path=str(path),
                digest=digest,
                physical=physical,
                version=report["version"],
            )
        self.db.execute(
            "INSERT OR REPLACE INTO observed VALUES(?,?,?,?,?)",
            (str(path), first, at, digest, physical),
        )
        status = "unmanaged"
        if link:
            receipt, _, _ = self.load(link["id"], current=False)
            status = "intact" if receipt["digest"] == digest else "modified"
        elif report["result"] == "skill_guard":
            status = "intact"
        elif own and report["reserved"]:
            status = "modified"
        return dict(
            path=str(path),
            physical=physical,
            source=source,
            first_seen=first,
            installed_at=link["installed_at"] if link else None,
            status=problem or status,
            new=not old,
            changed_since_last_seen=changed,
        ), digest, report


class ReadAhead:
    """Read the next skill folders in the background. Reading many small files is slow,
    above all on Windows, where security software checks each one."""

    def __init__(self, paths):
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(8)
        self.paths = deque(paths)
        self.jobs = {}
        self.seen = {}

    def read(self, path):
        """Returns the real path, the digest and the content, which is given only once."""
        while self.paths and len(self.jobs) < 16:
            following = self.paths.popleft()
            try:
                real = str(following.resolve(strict=True))
            except (OSError, RuntimeError):
                continue
            if real not in self.jobs and real not in self.seen:
                self.jobs[real] = self.pool.submit(survey, real, self.stop.is_set)
        real = str(path.resolve(strict=True))
        if real in self.seen:
            return real, self.seen[real], None
        job = self.jobs.pop(real, None)
        files, digest, skipped = job.result() if job else survey(real)
        self.seen[real] = digest
        return real, digest, (files, skipped)

    def close(self):
        self.stop.set()
        self.pool.shutdown()


ORDER = ("blocked", "partial", "not_scanned", "review", "no_findings", "skill_guard")


def unread(reason):
    return dict(
        digest=None,
        version=None,
        result="not_scanned",
        reasons={reason: 1},
        not_inspected=[],
        findings=[],
        reserved=False,
    )


def describe(files, digest, skipped):
    """Describe one distinct skill. Left-out files can never look like a clean result."""
    version, findings = examine(files)
    text = files.get("SKILL.md", {}).get("text", "").replace("\r\n", "\n")[:4096]
    if not files:
        result = "not_scanned"
    elif skipped:
        result = "partial"
    elif not findings:
        result = "no_findings"
    else:
        result = "blocked" if worst(findings) == "blocked" else "review"
    reasons = {}
    for item in skipped:
        reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
    return dict(
        digest=digest,
        version=version,
        result=result,
        reasons=reasons,
        not_inspected=skipped[:20],
        findings=findings,
        reserved="\nname: skill-guard\n" in "\n" + text,
    )


def judge(report, digest, own):
    """Recognize Skill Guard itself, and anything else that uses its name."""
    if own and digest == own:
        return dict(report, result="skill_guard", findings=[])
    if not report["reserved"]:
        return report
    detail = "Uses the name of Skill Guard but does not match the files from its setup."
    findings = [finding("identity", "block", "SKILL.md", detail), *report["findings"]]
    result = report["result"] if report["result"] in ("partial", "not_scanned") else "blocked"
    return dict(report, result=result, findings=findings)


def summarize(skills, broken, waiting):
    """Coverage first, so that a skill nobody checked cannot be mistaken for a safe one."""
    count = {name: sum(g["result"] == name for g in skills) for name in ORDER}
    places = [p for g in skills for p in g["locations"]]
    partial_blocked = sum(
        g["result"] == "partial" and worst(g["findings"]) == "blocked" for g in skills
    )
    reasons = {}
    for group in skills:
        for reason in group["reasons"]:
            reasons[reason] = reasons.get(reason, 0) + 1
    full = count["blocked"] + count["review"] + count["no_findings"]
    own = [p["status"] for g in skills if g["result"] == "skill_guard" for p in g["locations"]]
    total = len(skills) - count["skill_guard"]
    message = (
        f"{total} different skills in {len(places) - len(own)} places."
        f" {full} fully scanned: {count['blocked']} with blocking findings,"
        f" {count['review']} to review, {count['no_findings']} with no findings."
        f" {count['partial']} partly scanned, {partial_blocked} of them with blocking findings."
        f" {count['not_scanned']} not scanned."
        " Findings are pattern matches, not verdicts. Partly scanned or not scanned never means safe."
    )
    if waiting:
        message = (
            f"INCOMPLETE: {waiting} places are not checked yet. Run the same command again to"
            f" continue. So far: {message}"
        )
    return dict(
        message=message,
        complete=not waiting,
        places_left=waiting,
        different_skills=total,
        places=len(places) - len(own),
        fully_scanned=full,
        blocked=count["blocked"],
        review=count["review"],
        no_findings=count["no_findings"],
        partial=count["partial"],
        partial_blocked=partial_blocked,
        not_scanned=count["not_scanned"],
        broken_links=len(broken),
        reasons=reasons,
        new_places=sum(p["new"] for p in places),
        changed_places=sum(p["changed_since_last_seen"] for p in places),
        skill_guard="intact" if own else "not_confirmed",
    )


def shorten(group):
    rules = sorted({f["rule"] for f in group["findings"] if f["severity"] == "block"})
    places = group["locations"]
    return dict(
        name=group["name"],
        result=group["result"],
        blocking_rules=rules,
        reasons=group["reasons"],
        places=len(places),
        example=places[0]["path"],
        changed=any(p["changed_since_last_seen"] for p in places),
    )
