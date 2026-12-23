"""Trusted host library for INSTALL.md. No installer CLI, subprocesses or network."""

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / "skills/skill-guard"
sys.path.insert(0, str(SKILL / "scripts"))
from guardcore.artifacts import Refused, manifest, read_folder
from guardcore.targets import exclusive_rename

SHARED = ".agents/skills/skill-guard"
STATE = ".skill-guard"
ROUTING = STATE + "/routing"
# Detect profiles, never manufacture the presence of an application.
PROFILES = {
    "codex": (".codex", ".codex/AGENTS.md"),
    "claude": (".claude", ".claude/CLAUDE.md"),
    "gemini": (".gemini", ".gemini/GEMINI.md"),
    "opencode": (".config/opencode", ".config/opencode/AGENTS.md"),
    "copilot": (".copilot", ".copilot/copilot-instructions.md"),
    "pi": (".pi/agent", ".pi/agent/AGENTS.md"),
    "cursor": (".cursor", None),  # sessionStart supplies the identical block
    "cline": (".cline", "Documents/Cline/Rules/skill-guard.md"),
    "roo": (".roo", ".roo/rules/skill-guard.md"),
    "kiro": (".kiro", ".kiro/steering/skill-guard.md"),
    "qwen": (".qwen", ".qwen/QWEN.md"),
    "windsurf": (".codeium/windsurf", ".codeium/windsurf/memories/global_rules.md"),
}
# These agents also get a shell command check. The others get the policy alone.
CHECKED = {"claude", "cline", "codex", "copilot", "cursor", "gemini", "opencode", "pi"}
EXTRA = (".opencode/skill", ".gemini/config/skills", ".config/kimchi/harness/skills",
         ".astrbot/data/skills", ".posit/assistant/skills", ".snowflake/cortex/skills",
         ".tabnine/agent/skills")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def bundle():
    rows, digest = manifest(read_folder(SKILL))
    files = {}
    for p in sorted(HERE.iterdir()):
        if p.name in {"manifest.json", "__pycache__"}:
            continue
        if p.is_symlink() or not p.is_file():
            raise Refused("Unexpected integration entry")
        files[p.name] = sha(p.read_bytes())
    return {"skill": rows, "digest": digest, "integration": files}


def read(p):
    if not os.path.lexists(p):
        return None
    meta = p.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or
            meta.st_uid != os.getuid() or meta.st_mode & 0o022):
        raise Refused(f"Unsafe or redirected file: {p}")
    return p.read_bytes()


def location(home, relative):
    p = home / relative
    if not p.is_relative_to(home) or ".." in p.parts:
        raise Refused("Profile must be within the home directory")
    for parent in p.parents:
        if parent == home:
            break
        if parent.is_symlink() or (parent.exists() and (
                not parent.is_dir() or parent.stat().st_uid != os.getuid()
                or parent.stat().st_mode & 0o022)):
            raise Refused(f"Unsafe profile directory: {parent}")
    return p


def instructions(current, policy):
    if b"<!-- skill-guard:" in current:
        if current.count(b"<!-- skill-guard:") != 2 or current.count(policy) != 1:
            raise Refused("Modified or duplicated Skill Guard block. Review the conflict.")
        return current
    current.decode("utf-8")
    return current + (b"\n\n" if current else b"") + policy


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise Refused("Duplicate JSON key")
    return dict(pairs)


def configuration(existing, events, version=False):
    doc = json.loads(existing, object_pairs_hook=unique) if existing is not None else {}
    if version and doc.setdefault("version", 1) != 1:
        raise Refused("Unsupported hooks format")
    hooks = doc.setdefault("hooks", {})
    changed = False
    for event, item in events.items():
        group = hooks.setdefault(event, [])
        if not isinstance(group, list):
            raise Refused("Unsupported hook group")
        matches = [e for e in group if "/.skill-guard/routing/check.py" in json.dumps(e)]
        if matches and matches != [item]:
            raise Refused("Existing Skill Guard hook differs. Review the conflict.")
        if not matches:
            group.append(item)  # Preserve prior indices and trust decisions.
            changed = True
    return encoded(doc) if changed else existing


def profile_files(home, clients, interpreter):
    policy = (HERE / "POLICY.md").read_bytes()
    checker = str(home / ROUTING / "check.py")
    writes = {}

    def put(rel, data, executable=False, merge=False):
        p = location(home, rel)
        old = read(p)
        if old is not None and old != data and not merge:
            raise Refused(f"Occupied integration path: {p}")
        if old == data and bool(p.stat().st_mode & 0o111) != executable:
            raise Refused(f"Unexpected file mode: {p}")
        writes[p] = (old, data, executable)

    def command(client):
        return shlex.join([interpreter, "-I", "-S", "-B", checker, client])

    def config(rel, events, version=False):
        old = read(location(home, rel))
        put(rel, configuration(old, events, version), merge=True)

    put(ROUTING + "/POLICY.md", policy)
    put(ROUTING + "/check.py", (HERE / "check.py").read_bytes())
    for client in clients:
        _, rel = PROFILES[client]
        if rel:
            old = read(location(home, rel))
            put(rel, instructions(old or b"", policy), merge=True)
        cmd = command(client)
        handler = {"type": "command", "command": cmd, "timeout": 5}
        if client in {"codex", "claude"}:
            events = {"PreToolUse": {"matcher": "Bash|PowerShell" if client == "claude" else "Bash",
                                     "hooks": [handler]}}
            if client == "claude":
                events["PreSkillShellCommand"] = {"hooks": [handler]}
                config(".claude/settings.json", events)
            else:
                config(".codex/hooks.json", events)
                put(".codex/rules/skill-guard.rules", (HERE / "codex.rules").read_bytes())
        elif client == "gemini":
            config(".gemini/settings.json", {
                "BeforeTool": {"matcher": "^run_shell_command$", "hooks": [
                    {**handler, "name": "skill-guard", "timeout": 5000}]}})
        elif client == "cursor":
            config(".cursor/hooks.json", {
                "sessionStart": {"command": command("cursor-start")},
                "beforeShellExecution": {"command": cmd}}, True)
        elif client == "copilot":
            config(".copilot/hooks/skill-guard.json", {"preToolUse": {
                "type": "command", "bash": cmd, "timeoutSec": 5,
                "matcher": "^(bash|powershell|shell)$"}}, True)
        elif client == "cline":
            put("Documents/Cline/Hooks/PreToolUse", ("#!/bin/sh\nexec " + cmd + "\n").encode(), True)
        elif client in {"pi", "opencode"}:
            bridge = (HERE / "bridge.js").read_text()
            bridge = bridge.replace("__PYTHON__", json.dumps(interpreter))
            bridge = bridge.replace("__CHECK__", json.dumps(checker))
            folder = ".pi/agent/extensions" if client == "pi" else ".config/opencode/plugins"
            put(folder + "/skill-guard.js", (bridge + (HERE / (client + ".js")).read_text()).encode())
    return writes


def plan(home, revision, clients=None, extra_roots=()):
    """Preview a verified release. Return local data only. Never send the plan to a model."""
    home = Path(home).absolute()
    if home.resolve() != home or not home.is_dir() or home.stat().st_uid != os.getuid():
        raise Refused("Choose a real user-owned home")
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise Refused("Pin the verified release commit")
    release = bundle()
    if json.loads((HERE / "manifest.json").read_bytes()) != release:
        raise Refused("Incomplete or changed release. Check the verified revision.")
    state = location(home, STATE)
    if state.is_symlink() or (state.exists() and (not state.is_dir() or
            state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077)):
        raise Refused("Private state must be user-owned and 0700")
    if clients is None:
        clients = [name for name, (folder, _) in PROFILES.items() if (home / folder).is_dir()]
    clients = sorted(set(clients))
    if set(clients) - PROFILES.keys():
        raise Refused("Unknown client adapter")
    if "codex" in clients and (home / ".codex/AGENTS.override.md").exists():
        raise Refused("Resolve the Codex AGENTS.override.md conflict first")
    writes = profile_files(home, clients, str(Path(sys.executable).absolute()))
    canonical = location(home, SHARED)
    if os.path.lexists(canonical):
        if canonical.is_symlink() or manifest(read_folder(canonical))[1] != release["digest"]:
            raise Refused("Existing Skill Guard differs from the verified release")
    roots = {home / PROFILES[c][0] / "skills" for c in clients}
    roots.update(home / rel for rel in extra_roots)
    roots.update(p for rel in EXTRA if (p := home / rel).is_dir())
    for p in [*home.glob(".*/skills"), *home.glob(".config/*/skills")]:
        if p.is_dir() and not p.is_symlink() and any((d / "SKILL.md").is_file() for d in p.iterdir()):
            roots.add(p)
    aliases = []
    for root in sorted(roots - {canonical.parent}):
        target = location(home, root / "skill-guard")
        if os.path.lexists(target) and (not target.is_symlink() or
                                       target.resolve() != canonical or not canonical.exists()):
            raise Refused(f"Existing skill destination: {target}")
        aliases.append(target)
    return dict(home=home, revision=revision, clients=clients, release=release, writes=writes,
                canonical=canonical, aliases=aliases, extra_roots=tuple(extra_roots))


def preview(p):
    """Only safe summary values, never configuration file contents."""
    known = {p["home"] / PROFILES[c][0] for c in p["clients"]}
    return dict(revision=p["revision"], digest=p["release"]["digest"], clients=p["clients"],
                policy_sha256=p["release"]["integration"]["POLICY.md"],
                command_check=[c for c in p["clients"] if c in CHECKED],
                policy_only=[c for c in p["clients"] if c not in CHECKED],
                skill_only=[str(a.parent) for a in p["aliases"] if not known & set(a.parents)],
                skill_paths=list(map(str, [p["canonical"], *p["aliases"]])),
                changes=[str(path) for path, (old, new, _) in p["writes"].items() if old != new],
                links=[str(path) for path in p["aliases"] if not path.is_symlink()],
                create_shared=not p["canonical"].exists())


def replace(path, old, data, executable=False):
    if read(path) != old:
        raise Refused(f"File changed during setup: {path}")
    mode = stat.S_IMODE(path.stat().st_mode) if old is not None else (0o700 if executable else 0o600)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / "new"
        staged.write_bytes(data)
        staged.chmod(mode)
        if old is None:
            exclusive_rename(staged, path)
        else:
            os.replace(staged, path)


def verify(p):
    canonical = p["canonical"]
    if canonical.is_symlink() or manifest(read_folder(canonical))[1] != p["release"]["digest"]:
        raise Refused("The complete skill must match the release")
    for alias in p["aliases"]:
        if not alias.is_symlink() or alias.resolve(strict=True) != canonical:
            raise Refused(f"Incorrect skill link: {alias}")
    for path, (_, new, executable) in p["writes"].items():
        if read(path) != new or bool(path.stat().st_mode & 0o111) != executable:
            raise Refused(f"Integration verification failed: {path}")


def apply(p):
    """Apply only an explicitly authorized plan, after revalidating its input."""
    home = p["home"]
    if p != plan(home, p["revision"], p["clients"], p["extra_roots"]):
        raise Refused("Setup inputs have changed")
    summary = preview(p)
    state = home / STATE
    if not (summary["changes"] or summary["links"] or summary["create_shared"]):
        verify(p)
        return summary
    state.mkdir(mode=0o700, exist_ok=True)
    at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    backup = Path(tempfile.mkdtemp(prefix="setup-", dir=state))
    files, links, dirs = [], [], []
    canonical = p["canonical"]
    created = False

    def parents(path):
        missing = []
        while not path.exists():
            missing.append(path)
            path = path.parent
        for item in reversed(missing):
            item.mkdir(mode=0o700)
            dirs.append(item)

    try:
        if summary["create_shared"]:
            parents(canonical.parent)
            with tempfile.TemporaryDirectory(dir=state) as temp:
                tree = Path(temp) / "skill-guard"
                for row in p["release"]["skill"]:
                    f = tree / row["path"]
                    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    f.write_bytes((SKILL / row["path"]).read_bytes())
                    f.chmod(0o700 if row["executable"] else 0o600)
                if manifest(read_folder(tree))[1] != summary["digest"]:
                    raise Refused("Staging verification failed")
                exclusive_rename(tree, canonical)
                created = True
        for target in p["aliases"]:
            if not target.is_symlink():
                parents(target.parent)
                target.symlink_to(os.path.relpath(canonical, target.parent), target_is_directory=True)
                links.append(target)
        for path, (old, new, executable) in p["writes"].items():
            if old == new:
                continue
            parents(path.parent)
            if old is not None:
                saved = backup / path.relative_to(home)
                saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                saved.write_bytes(old)
                saved.chmod(0o600)
            replace(path, old, new, executable)
            files.append((path, old, new))
        verify(p)
        record = dict(summary, at=at, release=p["release"],
                      integration_files={str(k): sha(v[1]) for k, v in p["writes"].items()},
                      created_files=[str(f) for f, old, _ in files if old is None])
        replace(backup / "receipt.json", None, encoded(record))
        return dict(summary, receipt=str(backup / "receipt.json"))
    except BaseException:
        for path, old, new in reversed(files):
            if read(path) == new:
                if old is None:
                    path.unlink()
                else:
                    replace(path, new, old)
        for link in reversed(links):
            if link.is_symlink() and link.resolve() == canonical:
                link.unlink()
        if created and manifest(read_folder(canonical))[1] == summary["digest"]:
            import shutil
            shutil.rmtree(canonical)
        for directory in reversed(dirs):
            if not any(directory.iterdir()):
                directory.rmdir()
        raise
