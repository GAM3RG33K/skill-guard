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
from guardcore.artifacts import WINDOWS, Refused, manifest, read_folder, redirected, redirects
from guardcore.release import metadata_version, order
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
UNCHECKED = {"cline"} if WINDOWS else set()  # No confirmed Windows hook.
# Optional check for commands that a person types. Shell: (its file, the start file to edit)
TERMINALS = {
    "zsh": ("terminal.zsh", ".zshrc"),
    "bash": ("terminal.bash", ".bashrc"),
    "bash login": ("terminal.bash", ".bash_profile"),
    "fish": ("terminal.fish", None),  # fish loads every file in conf.d.
    "Windows PowerShell": ("terminal.ps1", "Documents/WindowsPowerShell/profile.ps1"),
    "PowerShell 7": ("terminal.ps1", "Documents/PowerShell/profile.ps1"),
}
# Start the full check only for lines with one of these. Every shell here reads this pattern.
WORDS = ("skill|skild|plugin|extension|firecrawl|clawd?hub|ctx7|rulesync|bmad|playbooks|agents-dev|"
         "(axm|pi|agents) +(install|sync)")
EXTRA = (".opencode/skill", ".gemini/config/skills", ".config/kimchi/harness/skills",
         ".astrbot/data/skills", ".posit/assistant/skills", ".snowflake/cortex/skills",
         ".tabnine/agent/skills")


def owned(meta, forbidden=0o022):
    """Windows has no owner ID or mode here. Everything must stay inside the profile."""
    return WINDOWS or (meta.st_uid == os.getuid() and not meta.st_mode & forbidden)


def executable_bit(path):
    return not WINDOWS and bool(path.stat().st_mode & 0o111)


def documents(home):
    """Windows can move Documents, for example into OneDrive."""
    if WINDOWS:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                folder = Path(os.path.expandvars(winreg.QueryValueEx(handle, "Personal")[0]))
            if folder.is_relative_to(home):
                return folder.relative_to(home).as_posix()
        except OSError:
            pass
    return "Documents"


def rule_file(home, client):
    rel = PROFILES[client][1]
    return rel.replace("Documents", documents(home), 1) if client == "cline" else rel


def plain(path):
    """A path that cmd.exe and PowerShell both read as one word, without quotes."""
    text = str(path)
    if not re.fullmatch(r"[\w.:\\~-]+", text, re.ASCII):
        import ctypes
        size = ctypes.windll.kernel32.GetShortPathNameW(text, None, 0)
        buffer = ctypes.create_unicode_buffer(size or 1)
        ctypes.windll.kernel32.GetShortPathNameW(text, buffer, size)
        text = buffer.value
        if not re.fullmatch(r"[\w.:\\~-]+", text, re.ASCII):
            raise Refused(f"Hooks cannot use this path because of spaces or symbols: {path}")
    return text


def link(target, canonical):
    """Link a folder. A Windows junction needs no administrator rights."""
    if WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(canonical), str(target))
    else:
        target.symlink_to(os.path.relpath(canonical, target.parent), target_is_directory=True)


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
        if redirected(p) or not p.is_file():
            raise Refused("Unexpected integration entry")
        files[p.name] = sha(p.read_bytes())
    return {"skill": rows, "digest": digest, "integration": files}


def read(p):
    if not os.path.lexists(p):
        return None
    meta = p.lstat()
    if (redirects(meta) or not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1
            or not owned(meta)):
        raise Refused(f"Unsafe or redirected file: {p}")
    return p.read_bytes()


def location(home, relative):
    p = home / relative
    if not p.is_relative_to(home) or ".." in p.parts:
        raise Refused("Profile must be within the home directory")
    for parent in p.parents:
        if parent == home:
            break
        if redirected(parent) or (parent.exists() and (
                not parent.is_dir() or not owned(parent.stat()))):
            raise Refused(f"Unsafe profile directory: {parent}")
    return p


def receipt(home):
    """The newest setup record. Only files that still match it may be replaced."""
    found = []
    for p in (home / STATE).glob("setup-*/receipt.json"):
        raw = read(location(home, p.relative_to(home)))
        row = json.loads(raw)
        if not all(k in row for k in ("at", "digest", "policy_sha256", "integration_files")):
            raise Refused(f"Unreadable setup receipt: {p}")
        found.append((row["at"], str(p), row))
    if not found:
        return None
    at, path, row = max(found, key=lambda item: item[:2])
    return dict(row, path=path)


def interpreter(home):
    """Keep the Python chosen by an earlier setup, so its hooks stay identical."""
    def commands(node):
        if isinstance(node, dict):
            if isinstance(node.get("args"), list) and isinstance(node.get("command"), str):
                yield [node["command"], *map(str, node["args"])]
            node = list(node.values())
        if isinstance(node, list):
            for item in node:
                yield from commands(item)
        elif isinstance(node, str) and "check.py" in node:
            yield node.split() if WINDOWS else shlex.split(node)

    checkers = {str(home / ROUTING / "check.py")}
    if WINDOWS:
        checkers.add(plain(home) + "\\.skill-guard\\routing\\check.py")

    for rel in (".claude/settings.json", ".codex/hooks.json", ".gemini/settings.json",
                ".cursor/hooks.json", ".copilot/hooks/skill-guard.json"):
        raw = read(location(home, rel))
        for argv in commands(json.loads(raw)) if raw else ():
            if (argv[1:4] == ["-I", "-S", "-B"] and argv[4:5] and argv[4] in checkers
                    and os.access(argv[0], os.X_OK)):
                return argv[0]
    return str(Path(sys.executable).absolute())


def instructions(current, policy, previous=None):
    if b"<!-- skill-guard:" in current:
        if current.count(b"<!-- skill-guard:") != 2:
            raise Refused("Duplicated Skill Guard block. Review the conflict.")
        if previous and current.count(previous) == 1:
            return current.replace(previous, policy)
        if current.count(policy) != 1:
            raise Refused("Modified or duplicated Skill Guard block. Review the conflict.")
        return current
    current.decode("utf-8")
    return current + (b"\n\n" if current else b"") + policy


def scripts_allowed(name):
    """PowerShell shows an error at every start if it may not run a profile. Then leave it out."""
    if name == "PowerShell 7":
        return any((Path(os.environ.get(v, "")) / "PowerShell/7/pwsh.exe").is_file()
                   for v in ("ProgramFiles", "ProgramW6432") if os.environ.get(v))
    import winreg
    policy = r"SOFTWARE\Policies\Microsoft\Windows\PowerShell"
    local = r"SOFTWARE\Microsoft\PowerShell\1\ShellIds\Microsoft.PowerShell"
    for root, key in [(winreg.HKEY_LOCAL_MACHINE, policy), (winreg.HKEY_CURRENT_USER, policy),
                      (winreg.HKEY_CURRENT_USER, local), (winreg.HKEY_LOCAL_MACHINE, local)]:
        try:
            with winreg.OpenKey(root, key) as handle:
                value = str(winreg.QueryValueEx(handle, "ExecutionPolicy")[0]).lower()
        except OSError:
            continue
        if value != "undefined":
            return value in {"remotesigned", "unrestricted", "bypass"}
    return False


def terminals(home):
    """Shells of this user that can get the terminal check, and the ones that cannot."""
    found, left = [], {}
    for name, (_, start) in TERMINALS.items():
        if ("PowerShell" in name) != WINDOWS:
            continue
        if name == "fish":
            if (home / ".config/fish").is_dir():
                found.append(name)
            continue
        if WINDOWS:
            if not scripts_allowed(name):
                left[name] = "It is missing, or its settings do not allow profile scripts."
                continue
        elif not os.path.lexists(home / start):
            continue
        try:
            path = location(home, start.replace("Documents", documents(home), 1) if WINDOWS else start)
            (read(path) or b"").decode("utf-8")
            found.append(name)
        except (Refused, UnicodeDecodeError):
            left[name] = f"Skill Guard cannot safely edit {start}. It is linked, shared or not UTF-8."
    return found, left


def quoted(name, text):
    if name.endswith("fish"):
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if name.endswith("ps1"):
        return "'" + text.replace("'", "''") + "'"
    return shlex.quote(text)


def start_block(home, name):
    """The marked lines for a shell's start file. They do nothing once the file is gone."""
    file = f"{ROUTING}/{name}"
    if name.endswith("ps1"):
        line = f'if (Test-Path "$HOME/{file}") {{ . "$HOME/{file}" }}'
    else:
        line = f'if [ -r "$HOME/{file}" ]; then . "$HOME/{file}"; fi'
    return f"# skill-guard:begin v1\n{line}\n# skill-guard:end\n".encode()


def with_block(current, block):
    if b"# skill-guard:" in current:
        if current.count(b"# skill-guard:") != 2 or current.count(block) != 1:
            raise Refused("Modified Skill Guard lines in a shell start file. Review the conflict.")
        return current
    return current + (b"" if not current or current.endswith(b"\n") else b"\n") + block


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
        matches = [e for e in group if "/.skill-guard/routing/check.py" in json.dumps(e).replace("\\\\", "/")]
        if matches and matches != [item]:
            raise Refused("Existing Skill Guard hook differs. Review the conflict.")
        if not matches:
            group.append(item)  # Preserve prior indices and trust decisions.
            changed = True
    return encoded(doc) if changed else existing


def profile_files(home, clients, python, prior=None, shells=()):
    policy = (HERE / "POLICY.md").read_bytes()
    checker = str(home / ROUTING / "check.py")
    writes = {}
    recorded = prior["integration_files"] if prior else {}
    previous = read(location(home, ROUTING + "/POLICY.md"))
    if not prior or previous is None or sha(previous) != prior["policy_sha256"]:
        previous = None

    def put(rel, data, executable=False, merge=False):
        p = location(home, rel)
        old = read(p)
        if old is not None and old != data and not merge and recorded.get(str(p)) != sha(old):
            raise Refused(f"Occupied integration path: {p}")
        if old == data and executable_bit(p) != (executable and not WINDOWS):
            raise Refused(f"Unexpected file mode: {p}")
        writes[p] = (old, data, executable)

    def command(client):
        if WINDOWS:
            return " ".join([plain(python), "-I", "-S", "-B",
                             plain(home) + "\\.skill-guard\\routing\\check.py", client])
        return shlex.join([python, "-I", "-S", "-B", checker, client])

    def config(rel, events, version=False):
        old = read(location(home, rel))
        put(rel, configuration(old, events, version), merge=True)

    put(ROUTING + "/POLICY.md", policy)
    put(ROUTING + "/check.py", (HERE / "check.py").read_bytes())
    put(ROUTING + "/watch.py", (HERE / "watch.py").read_bytes())
    if shells:
        put(ROUTING + "/terminal.py", (HERE / "terminal.py").read_bytes())
    for shell in shells:
        name, start = TERMINALS[shell]
        text = (HERE / name).read_text(encoding="utf-8")
        for mark, value in [("__WORDS__", WORDS), ("__PYTHON__", python),
                            ("__TERMINAL__", str(home / ROUTING / "terminal.py"))]:
            text = text.replace(mark, quoted(name, value))
        if start is None:
            put(".config/fish/conf.d/skill-guard.fish", text.encode())
            continue
        if WINDOWS:
            start = start.replace("Documents", documents(home), 1)
        # Windows PowerShell reads a file without this mark in the local code page.
        put(f"{ROUTING}/{name}", text.encode("utf-8-sig" if name.endswith("ps1") else "utf-8"))
        put(start, with_block(read(location(home, start)) or b"", start_block(home, name)), merge=True)
    for client in clients:
        rel = rule_file(home, client)
        if rel:
            old = read(location(home, rel))
            put(rel, instructions(old or b"", policy, previous), merge=True)
        # On Windows these agents start hooks through a shell. The others do not.
        shell = client in {"codex", "copilot", "cursor", "gemini"}
        cmd = command(client) if shell or not WINDOWS else None
        handler = {"type": "command", "command": cmd, "timeout": 5}
        if WINDOWS and client == "claude":
            # Started directly, so it works with or without Git Bash.
            handler = {"type": "command", "command": python,
                       "args": ["-I", "-S", "-B", checker, client], "timeout": 5}
        begin = dict(handler, timeout=10)
        if "args" in begin:
            begin["args"] = [*handler["args"][:-1], client + "-start"]
        elif cmd:
            begin["command"] = command(client + "-start")
        if client in {"codex", "claude"}:
            events = {"PreToolUse": {"matcher": "Bash|PowerShell" if client == "claude" else "Bash",
                                     "hooks": [handler]},
                      "SessionStart": {"matcher": "startup|resume", "hooks": [begin]}}
            if client == "claude":
                events["PreSkillShellCommand"] = {"hooks": [handler]}
                config(".claude/settings.json", events)
            else:
                config(".codex/hooks.json", events)
                put(".codex/rules/skill-guard.rules", (HERE / "codex.rules").read_bytes())
        elif client == "gemini":
            config(".gemini/settings.json", {
                "BeforeTool": {"matcher": "^run_shell_command$", "hooks": [
                    {**handler, "name": "skill-guard", "timeout": 5000}]},
                "SessionStart": {"hooks": [
                    {**begin, "name": "skill-guard-start", "timeout": 10000}]}})
        elif client == "cursor":
            config(".cursor/hooks.json", {
                "sessionStart": {"command": command("cursor-start")},
                "beforeShellExecution": {"command": cmd}}, True)
        elif client == "copilot":
            config(".copilot/hooks/skill-guard.json", {"preToolUse": {
                "type": "command", ("powershell" if WINDOWS else "bash"): cmd, "timeoutSec": 5,
                "matcher": "^(bash|powershell|shell)$"}, "sessionStart": {
                "type": "command", ("powershell" if WINDOWS else "bash"): begin["command"],
                "timeoutSec": 10}}, True)
        elif client == "cline" and not WINDOWS:
            put("Documents/Cline/Hooks/PreToolUse", ("#!/bin/sh\nexec " + cmd + "\n").encode(), True)
        elif client in {"pi", "opencode"}:
            bridge = (HERE / "bridge.js").read_text(encoding="utf-8")
            bridge = bridge.replace("__PYTHON__", json.dumps(python))
            bridge = bridge.replace("__CHECK__", json.dumps(checker))
            folder = ".pi/agent/extensions" if client == "pi" else ".config/opencode/plugins"
            put(folder + "/skill-guard.js", (bridge + (HERE / (client + ".js")).read_text(encoding="utf-8")).encode())
    return writes


def plan(home, revision, clients=None, extra_roots=(), terminal=False):
    """Preview a verified release. Return local data only. Never send the plan to a model.

    terminal=True adds the optional check for typed commands. An update keeps it.
    """
    home = Path(home).absolute()
    if home.resolve() != home or not home.is_dir() or not owned(home.stat(), 0):
        raise Refused("Choose a real user-owned home")
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise Refused("Pin the verified release commit")
    release = bundle()
    if json.loads((HERE / "manifest.json").read_bytes()) != release:
        raise Refused("Incomplete or changed release. Check the verified revision.")
    state = location(home, STATE)
    if redirected(state) or (state.exists() and (
            not state.is_dir() or not owned(state.stat(), 0o077))):
        raise Refused("Private state must be user-owned and 0700")
    if clients is None:
        clients = [name for name, (folder, _) in PROFILES.items() if (home / folder).is_dir()]
    clients = sorted(set(clients))
    if set(clients) - PROFILES.keys():
        raise Refused("Unknown client adapter")
    if "codex" in clients and (home / ".codex/AGENTS.override.md").exists():
        raise Refused("Resolve the Codex AGENTS.override.md conflict first")
    prior = receipt(home)
    available, left = terminals(home)
    shells = available if terminal else [s for s in (prior or {}).get("terminal", ()) if s in available]
    writes = profile_files(home, clients, interpreter(home), prior, shells)
    version, update_from = metadata_version(read_folder(SKILL)), None
    canonical = location(home, SHARED)
    if os.path.lexists(canonical):
        if redirected(canonical):
            raise Refused("Existing Skill Guard differs from the verified release")
        files = read_folder(canonical)
        current = manifest(files)[1]
        if current != release["digest"]:
            if not prior or current != prior["digest"]:
                raise Refused("Existing Skill Guard differs from the verified release")
            update_from = metadata_version(files)
            if order(version) <= order(update_from):
                raise Refused("Setup can only replace Skill Guard with a newer version")
    roots = {home / PROFILES[c][0] / "skills" for c in clients}
    roots.update(home / rel for rel in extra_roots)
    roots.update(p for rel in EXTRA if (p := home / rel).is_dir())
    for p in [*home.glob(".*/skills"), *home.glob(".config/*/skills")]:
        if p.is_dir() and not redirected(p) and any((d / "SKILL.md").is_file() for d in p.iterdir()):
            roots.add(p)
    aliases = []
    for root in sorted(roots - {canonical.parent}):
        target = location(home, root / "skill-guard")
        if os.path.lexists(target) and (not redirected(target) or
                                       target.resolve() != canonical or not canonical.exists()):
            raise Refused(f"Existing skill destination: {target}")
        aliases.append(target)
    return dict(home=home, revision=revision, version=version, update_from=update_from,
                prior=prior, clients=clients, release=release, writes=writes,
                canonical=canonical, aliases=aliases, extra_roots=tuple(extra_roots),
                terminal=shells, terminal_available=available, terminal_left=left,
                terminal_wanted=terminal)


def preview(p):
    """Only safe summary values, never configuration file contents."""
    known = {p["home"] / PROFILES[c][0] for c in p["clients"]}
    return dict(revision=p["revision"], version=p["version"], update_from=p["update_from"],
                digest=p["release"]["digest"], clients=p["clients"],
                policy_sha256=p["release"]["integration"]["POLICY.md"],
                command_check=[c for c in p["clients"] if c in CHECKED - UNCHECKED],
                policy_only=[c for c in p["clients"] if c not in CHECKED - UNCHECKED],
                skill_only=[str(a.parent) for a in p["aliases"] if not known & set(a.parents)],
                terminal=p["terminal"], terminal_available=p["terminal_available"],
                terminal_left=p["terminal_left"],
                skill_paths=list(map(str, [p["canonical"], *p["aliases"]])),
                changes=[str(path) for path, (old, new, _) in p["writes"].items() if old != new],
                links=[str(path) for path in p["aliases"] if not redirected(path)],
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
    if redirected(canonical) or manifest(read_folder(canonical))[1] != p["release"]["digest"]:
        raise Refused("The complete skill must match the release")
    for alias in p["aliases"]:
        if not redirected(alias) or alias.resolve(strict=True) != canonical:
            raise Refused(f"Incorrect skill link: {alias}")
    for path, (_, new, executable) in p["writes"].items():
        if read(path) != new or executable_bit(path) != (executable and not WINDOWS):
            raise Refused(f"Integration verification failed: {path}")


def apply(p):
    """Apply only an explicitly authorized plan, after revalidating its input."""
    home = p["home"]
    if p != plan(home, p["revision"], p["clients"], p["extra_roots"], p["terminal_wanted"]):
        raise Refused("Setup inputs have changed")
    summary = preview(p)
    state = home / STATE
    if not (summary["changes"] or summary["links"] or summary["create_shared"] or p["update_from"]):
        verify(p)
        return summary
    state.mkdir(mode=0o700, exist_ok=True)
    at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    backup = Path(tempfile.mkdtemp(prefix="setup-", dir=state))
    files, links, dirs = [], [], []
    canonical = p["canonical"]
    created = replaced = False
    retired = backup / "previous-skill"

    def parents(path):
        missing = []
        while not path.exists():
            missing.append(path)
            path = path.parent
        for item in reversed(missing):
            item.mkdir(mode=0o700)
            dirs.append(item)

    try:
        if summary["create_shared"] or p["update_from"]:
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
                if p["update_from"]:
                    exclusive_rename(canonical, retired)
                    replaced = True
                    if manifest(read_folder(retired))[1] != p["prior"]["digest"]:
                        raise Refused("Skill Guard changed during the update")
                exclusive_rename(tree, canonical)
                created = True
        for target in p["aliases"]:
            if not redirected(target):
                parents(target.parent)
                link(target, canonical)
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
                      created_files=sorted({str(f) for f, old, _ in files if old is None}
                                           | set(p["prior"]["created_files"] if p["prior"] else ())),
                      previous_receipt=p["prior"]["path"] if p["prior"] else None)
        replace(backup / "receipt.json", None, encoded(record))
        return dict(summary, receipt=str(backup / "receipt.json"))
    except BaseException:
        for path, old, new in reversed(files):
            if read(path) == new:
                if old is None:
                    path.unlink()
                else:
                    replace(path, new, old)
        for alias in reversed(links):
            if redirected(alias) and alias.resolve() == canonical:
                alias.unlink()
        if created and manifest(read_folder(canonical))[1] == summary["digest"]:
            import shutil
            shutil.rmtree(canonical)
        if replaced and not os.path.lexists(canonical):
            exclusive_rename(retired, canonical)
        for directory in reversed(dirs):
            if not any(directory.iterdir()):
                directory.rmdir()
        raise
