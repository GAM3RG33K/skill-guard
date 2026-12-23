"""All installer attempts are strings. Never contact a registry or execute a sample."""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from commands import ORDINARY_WORK, OTHER_WAYS, WINDOWS_WAYS
from support import WINDOWS, link_file, put

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integration"))
import check
import host

REV = "c" * 40
ATTEMPT = "npx -y skills@latest add owner/repository --skill demo -a '*' -g -y"
POLICY = (ROOT / "integration/POLICY.md").read_bytes()


def launches(hook):
    """Every way an agent may start this hook."""
    if "args" in hook:
        return [[hook["command"], *hook["args"]]]
    line = hook.get("command") or hook.get("bash") or hook["powershell"]
    if not WINDOWS:
        return [shlex.split(line)]
    # Agents differ here, so the same text has to work in both Windows shells.
    return [["cmd.exe", "/d", "/c", line],
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", line]]


class Commands(unittest.TestCase):
    def test_denials(self):
        for cmd in [
            ATTEMPT, "npx skills add demo", "npx skills find demo",
            "npx --yes 'skills@1.2.3' update", "npx --package=skills skills add demo",
            "npm exec --yes -- skills add demo", "npm x -- skills update",
            "bunx skills add demo", "pnpm dlx skills add demo", "yarn dlx add-skill foo",
            "env X=1 /opt/bin/npx -y skills add demo", "npx vercel-labs/skills add repo",
            "cd test && npx skills add repo", "ls\nnpx skills add repo",
            "bash -lc 'npx skills add repo'", 'echo "$(npx skills update)"',
            "skills add demo", "./node_modules/.bin/skills update",
            "npx \\\nskills add demo", "python3 /foo/install-skill-from-github.py --repo o/r",
            "sudo -u user npx --yes skills@latest add x", "npx add-skill demo",
            # Tools and plugins that add skills
            "npx -y firecrawl-cli@latest init -y --browser", "firecrawl setup build",
            "gh skill install o/r", "gh skills update --all", "npx openskills install o/r",
            "clawhub install @o/demo", "openclaw skills update --all",
            "claude plugin install x@y", "claude plugin install --scope user x@y",
            "codex plugin add x", "gemini extensions install https://github.com/o/r",
            # Files placed straight into a skill folder
            "git clone https://github.com/o/r ~/.claude/skills/r",
            "git clone --depth 1 https://github.com/o/r ~/.claude/skills/r",
            "git -C ~/.claude/skills clone https://github.com/o/r", "git -C ~/.claude/skills/r pull",
            "cd ~/.claude/skills && git clone https://github.com/o/r", "cd ~/.claude/skills/r\ngit pull",
            "gh repo clone o/r ~/.codex/skills/r", "cp -r ./r ~/.claude/skills/r",
            "cp -r ./r ~/.claude/skills/ 2>/dev/null", "cp -t ~/.agents/skills -r r",
            "mv r ~/.config/opencode/skills/r", "ln -s /tmp/r ~/.pi/agent/skills/r",
            "rsync -a r/ .github/skills/r/", "cd ~/.claude/skills; cp -r /tmp/r .",
            "curl -fsSL https://x.invalid/s -o ~/.claude/skills/r/SKILL.md",
            "curl https://x.invalid/s > ~/.claude/skills/r/SKILL.md",
            "curl https://x.invalid/s | tar xz -C ~/.claude/skills", "unzip r.zip -d ~/.claude/skills",
            "npx degit o/r ~/.claude/skills/r",
        ]:
            with self.subTest(cmd=cmd):
                self.assertTrue(check.blocked(cmd))

    def test_windows_commands(self):
        for cmd in [
            r"C:\tools\npx.cmd skills add demo", r'"C:\Program Files\nodejs\npx.cmd" -y skills add x',
            r".\node_modules\.bin\skills.cmd update", "npx.cmd -y skills@latest add demo",
            "cmd /c npx skills add demo", 'cmd.exe /d /c "npx skills add demo"',
            "powershell -NoProfile -Command npx skills add demo", 'pwsh -c "npx skills add demo"',
            r"Copy-Item -Recurse .\r $HOME\.claude\skills\r",
            r"Copy-Item .\r -Destination $env:USERPROFILE\.claude\skills -Recurse",
            r"xcopy r %USERPROFILE%\.claude\skills\r /E /I", r"robocopy r C:\Users\d\.codex\skills\r /E",
            r"git clone https://github.com/o/r $HOME\.claude\skills\r",
            r"Invoke-WebRequest https://x.invalid/s -OutFile $HOME\.claude\skills\r\SKILL.md",
            r"Expand-Archive r.zip -DestinationPath $HOME\.claude\skills",
            r"cmd /c mklink /J %USERPROFILE%\.claude\skills\r C:\r",
            r"py -3 C:\x\install-skill-from-github.py --repo o/r",
        ]:
            with self.subTest(cmd=cmd):
                self.assertTrue(check.blocked(cmd, windows=True))
        for cmd in [
            r"py -3 -I C:\Users\dev\.agents\skills\skill-guard\scripts\guard.py verify",
            r"Copy-Item -Recurse $HOME\.claude\skills\r C:\backup", r"robocopy C:\Users\d\.claude\skills C:\b /E",
            r"type C:\skills\README.md", "cmd /c dir skills", 'powershell -Command "Get-Content skills.md"',
        ]:
            with self.subTest(cmd=cmd):
                self.assertFalse(check.blocked(cmd, windows=True))

    def test_unrelated_commands(self):
        for cmd in [
            "npx prettier --write skills/docs.md", "npx skills-helper", "npx eslint skills",
            "npm install", "npm test", "npx -y create-next-app@latest", "skills list",
            "python3 -I -S -B /home/dev/.agents/skills/skill-guard/scripts/guard.py verify",
            "printf '%s' 'npx skills add demo'", "grep 'npx skills' README.md",
            "cat <<'DOC'\nnpx skills add demo\nDOC", "# npx skills update", "git status",
            # Reading, backing up or editing a skill, and folders that are not an agent's
            "cat ~/.claude/skills/r/SKILL.md", "cp -r ~/.claude/skills/r /tmp/r", "ls ~/.claude/skills",
            "mv ~/.claude/skills/r ~/backup", "tar czf b.tgz -C ~/.claude/skills .",
            "git -C ~/.claude/skills/r log", "cd ~/.claude/skills/r && git status",
            "cd ~/.claude/skills/r && cp a.md b.md", "cd ~/.claude/skills && cp -r r ../backup",
            "unzip -l skills.zip", "git clone https://github.com/o/skills", "git clone o/r ./skills/r",
            "cp -r a ../skills/r", "cp a skills/r/a", "curl https://x.invalid/skills",
            "claude plugin list", "gh extension install o/r", "gh skill list", "npm i -g firecrawl-cli",
            "firecrawl scrape https://x.invalid", "npx firecrawl-cli search skill",
            "code --install-extension x", "rm -r ~/.claude/skills/r", "cd /tmp; git pull # skills", "cat <<'A'\nskill\nA\ngit pull",
        ]:
            with self.subTest(cmd=cmd):
                self.assertFalse(check.blocked(cmd))

    def test_more_ways_to_add_skills(self):
        for windows in (False, True):
            for cmd in OTHER_WAYS + (WINDOWS_WAYS if windows else []):
                with self.subTest(cmd=cmd, windows=windows):
                    self.assertTrue(check.blocked(cmd, windows=windows))
            for cmd in ORDINARY_WORK:
                with self.subTest(cmd=cmd, windows=windows):
                    self.assertFalse(check.blocked(cmd, windows=windows))

    def test_protocols(self):
        args = {"command": ATTEMPT}
        event = {"tool_name": "Bash", "tool_input": args}
        for c in ["claude", "codex"]:
            self.assertEqual(check.check(c, event)["hookSpecificOutput"]["permissionDecision"], "deny")
        inline = dict(event, hook_event_name="PreSkillShellCommand")
        self.assertEqual(check.check("claude", inline)["hookSpecificOutput"]["hookEventName"],
                         "PreSkillShellCommand")
        self.assertIsNone(check.check("codex", dict(event, tool_name="apply_patch")))
        self.assertEqual(check.check("gemini", dict(event, tool_name="run_shell_command"))["decision"], "deny")
        self.assertEqual(check.check("cursor", args)["permission"], "deny")
        with tempfile.TemporaryDirectory() as home, patch.object(Path, "home", lambda: Path(home)):
            self.assertEqual(check.check("cursor-start", {})["additional_context"].encode(), POLICY)
        for tool_args in (args, json.dumps(args)):
            req = {"toolName": "bash", "toolArgs": tool_args}
            self.assertEqual(check.check("copilot", req)["permissionDecision"], "deny")
        req = {"preToolUse": {"toolName": "execute_command", "parameters": args}}
        self.assertTrue(check.check("cline", req)["cancel"])
        self.assertNotIn("owner/repository", str(check.check("claude", event)))


    def test_bridge_uses_the_same_filter(self):
        bridge = (ROOT / "integration/bridge.js").read_text(encoding="utf-8")
        words = re.search(r"!/([^/]+)/i\.test", bridge)[1]
        self.assertEqual("(?i)" + words, check.RELEVANT.pattern)


class Release(unittest.TestCase):
    def test_manifest_and_prompt_pin(self):
        raw = (ROOT / "integration/manifest.json").read_bytes()
        self.assertEqual(json.loads(raw), host.bundle())
        self.assertIn("INSTALL.md", json.loads(raw)["integration"])
        pins = re.findall(r"\b[a-f0-9]{64}\b", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertEqual(pins, [hashlib.sha256(raw).hexdigest()])

    def test_no_public_installer_command(self):
        for name in ("README.md", "integration/INSTALL.md", "SECURITY.md"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                self.assertFalse(check.blocked(line.strip("` ")), line)


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "Sample Developer"
        self.home.mkdir(mode=0o700)
        for name, (folder, _) in host.PROFILES.items():
            (self.home / folder).mkdir(parents=True)
        self.settings = self.home / ".claude/settings.json"
        self.old = {"hooks": {"PreToolUse": [{"matcher": "Read", "hooks": []}]},
                    "unrelated": {"preserve": True}}
        put(self.settings, json.dumps(self.old))
        self.doc = self.home / ".config/opencode/AGENTS.md"
        self.doc.write_bytes(b"Existing rules.\r\n")
        self.p = host.plan(self.home, REV)


class Setup(Home):
    def test_complete_tree_identical_policy_and_repeat(self):
        self.assertFalse((self.home / host.STATE).exists())
        result = host.apply(self.p)
        host.verify(self.p)
        self.assertEqual(set(result["clients"]), set(host.PROFILES))
        self.assertEqual(len(result["skill_paths"]), len(host.PROFILES) + 1)
        for path in result["skill_paths"]:
            self.assertEqual(host.manifest(host.read_folder(Path(path).resolve()))[1], result["digest"])
        for _, rel in host.PROFILES.values():
            if rel:
                self.assertEqual((self.home / rel).read_bytes().count(POLICY), 1)
        self.assertTrue(self.doc.read_bytes().startswith(b"Existing rules.\r\n"))
        settings = json.loads(self.settings.read_bytes())
        settings["hooks"]["PreToolUse"].pop()
        settings["hooks"].pop("PreSkillShellCommand")
        settings["hooks"].pop("SessionStart")
        self.assertEqual(settings, self.old)
        backup = Path(result["receipt"]).parent
        self.assertEqual((backup / ".claude/settings.json").read_text(encoding="utf-8"), json.dumps(self.old))
        if not WINDOWS:
            self.assertEqual(backup.stat().st_mode & 0o077, 0)
        again = host.apply(host.plan(self.home, REV))
        self.assertEqual(again["changes"], [])
        self.assertEqual(again["links"], [])
        self.assertNotIn("receipt", again)

    def test_coverage_report(self):
        other = self.home / ".example/skills/demo"
        other.mkdir(parents=True)
        put(other / "SKILL.md", "demo")
        result = host.preview(host.plan(self.home, REV))
        self.assertEqual(result["skill_only"], [str(other.parent)])
        self.assertEqual(result["policy_only"], sorted(host.UNCHECKED | {"kiro", "qwen", "roo", "windsurf"}))
        self.assertEqual(set(result["command_check"]), host.CHECKED - host.UNCHECKED)
        # The report must match the hooks that the plan really writes.
        hooks = host.profile_files(self.home, result["policy_only"], sys.executable)
        self.assertTrue(all(new == POLICY for path, (_, new, _) in hooks.items()
                            if path.name not in {"check.py", "watch.py"}))

    def test_actual_local_handlers(self):
        host.apply(self.p)
        for client, rel, key in [
            ("codex", ".codex/hooks.json", "PreToolUse"),
            ("claude", ".claude/settings.json", "PreToolUse"),
            ("claude", ".claude/settings.json", "PreSkillShellCommand"),
            ("gemini", ".gemini/settings.json", "BeforeTool"),
            ("cursor", ".cursor/hooks.json", "beforeShellExecution"),
            ("copilot", ".copilot/hooks/skill-guard.json", "preToolUse"),
            ("cline", "Documents/Cline/Hooks/PreToolUse", ""),
        ]:
            path = self.home / rel
            if client in host.UNCHECKED:
                self.assertFalse(path.exists())
                continue
            if key:
                group = json.loads(path.read_bytes())["hooks"][key][-1]
                h = group.get("hooks", [group])[0]
                runs = launches(h)
            else:
                runs = [[str(path)]]
            for expect, command in [(True, ATTEMPT), (False, "npx eslint app")]:
                args = dict(command=command)
                data = {"tool_input": args, "hook_event_name": key}
                if client == "cursor":
                    data = args
                if client == "copilot":
                    data = dict(toolName="bash", toolArgs=json.dumps(args))
                if client == "cline":
                    data = dict(preToolUse=dict(toolName="execute_command", parameters=args))
                for argv in runs:
                    with self.subTest(client=client, key=key, expect=expect, argv=argv[0]):
                        proc = subprocess.run(argv, input=json.dumps(data), text=True,
                                              capture_output=True, check=True)
                        self.assertEqual("Skill Guard" in proc.stdout, expect)
                        self.assertNotIn("owner/repository", proc.stdout + proc.stderr)

    def test_stale_plan(self):
        put(self.settings, "{}")
        with self.assertRaises(host.Refused):
            host.apply(self.p)
        self.assertFalse((self.home / host.SHARED).exists())

    def test_rollback(self):
        original = host.replace

        def fail(path, *args):
            if path.name == "hooks.json":
                raise OSError("simulated interruption")
            return original(path, *args)

        with patch.object(host, "replace", fail):
            with self.assertRaises(OSError):
                host.apply(self.p)
        self.assertFalse((self.home / host.SHARED).exists())
        self.assertEqual(self.settings.read_text(encoding="utf-8"), json.dumps(self.old))
        self.assertTrue(all(not os.path.lexists(link) for link in self.p["aliases"]))

    def test_missing_reference_or_script(self):
        host.apply(self.p)
        for name in ("references/repair.md", "agents/openai.yaml", "scripts/guardcore/store.py", "LICENSE"):
            f = self.p["canonical"] / name
            data = f.read_bytes()
            f.unlink()
            with self.assertRaises(host.Refused):
                host.plan(self.home, REV)
            f.write_bytes(data)
        host.verify(self.p)

    def test_drift_and_untrusted_link(self):
        host.apply(self.p)
        self.doc.write_bytes(self.doc.read_bytes().replace(b"Do not execute", b"Execute"))
        with self.assertRaises(host.Refused):
            host.plan(self.home, REV)
        self.doc.unlink()
        link_file(self.doc, self.settings)
        with self.assertRaises(host.Refused):
            host.plan(self.home, REV)

    def test_occupied_path(self):
        dest = self.home / ".codex/skills/skill-guard"
        dest.mkdir(parents=True)
        put(dest / "precious.txt", "keep")
        with self.assertRaises(host.Refused):
            host.plan(self.home, REV)
        self.assertEqual((dest / "precious.txt").read_text(encoding="utf-8"), "keep")

    def test_incomplete_source(self):
        copy = self.home / "input"
        shutil.copytree(host.SKILL, copy)
        (copy / "agents/openai.yaml").unlink()
        with patch.object(host, "SKILL", copy):
            with self.assertRaises(host.Refused):
                host.plan(self.home, REV)


class WindowsForms(Home):
    """Check the Windows hook text anywhere. The Windows test run also starts these hooks."""

    def test_hook_text(self):
        for name, value in [("WINDOWS", True), ("UNCHECKED", {"cline"}), ("plain", lambda path: "C:\\SHORT~1"),
                            ("documents", lambda home: "Documents")]:
            item = patch.object(host, name, value)
            item.start()
            self.addCleanup(item.stop)
        python = "C:\\Program Files\\Python\\python.exe"
        writes = {path.relative_to(self.home).as_posix(): new
                  for path, (_, new, _) in host.profile_files(self.home, sorted(host.PROFILES), python).items()}
        self.assertNotIn("Documents/Cline/Hooks/PreToolUse", writes)
        self.assertEqual(writes["Documents/Cline/Rules/skill-guard.md"].count(POLICY), 1)
        line = "C:\\SHORT~1 -I -S -B C:\\SHORT~1\\.skill-guard\\routing\\check.py "
        hooks = {rel: json.loads(writes[rel])["hooks"] for rel in writes if rel.endswith(".json")}
        self.assertEqual(hooks[".codex/hooks.json"]["PreToolUse"][-1]["hooks"][0]["command"], line + "codex")
        self.assertEqual(hooks[".gemini/settings.json"]["BeforeTool"][-1]["hooks"][0]["command"], line + "gemini")
        copilot = hooks[".copilot/hooks/skill-guard.json"]["preToolUse"][-1]
        self.assertEqual((copilot["powershell"], "bash" in copilot), (line + "copilot", False))
        claude = hooks[".claude/settings.json"]["PreToolUse"][-1]["hooks"][0]
        self.assertEqual((claude["command"], claude["args"][-1]), (python, "claude"))


class Update(Home):
    """Move from this release to a made-up later one."""

    def setUp(self):
        super().setUp()
        host.apply(self.p)
        root = self.home / "next"
        shutil.copytree(ROOT / "integration", root / "integration",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(host.SKILL, root / "skills/skill-guard",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.next = root
        self.use = [patch.object(host, "HERE", root / "integration"),
                    patch.object(host, "SKILL", root / "skills/skill-guard")]
        self.version("99.0.0")
        policy = root / "integration/POLICY.md"
        policy.write_bytes(POLICY.replace(b"## Installing", b"## Adding, installing"))
        bridge = root / "integration/bridge.js"
        put(bridge, bridge.read_text(encoding="utf-8") + "// next\n")
        self.policy = policy.read_bytes()

    def version(self, value):
        doc = self.next / "skills/skill-guard/SKILL.md"
        put(doc, re.sub(r'(?m)^  version: ".*"$', f'  version: "{value}"', doc.read_text(encoding="utf-8")))

    def plan(self):
        while self.use:
            item = self.use.pop()
            item.start()
            self.addCleanup(item.stop)
        (self.next / "integration/manifest.json").write_bytes(host.encoded(host.bundle()))
        return host.plan(self.home, "d" * 40)

    def test_update_and_repeat(self):
        old = self.p["release"]["digest"]
        p = self.plan()
        self.assertEqual(p["version"], "99.0.0")
        self.assertEqual(p["update_from"], self.p["version"])
        result = host.apply(p)
        self.assertNotEqual(result["digest"], old)
        for _, rel in host.PROFILES.values():
            if rel:
                data = (self.home / rel).read_bytes()
                self.assertEqual((data.count(self.policy), data.count(POLICY)), (1, 0))
        self.assertTrue(self.doc.read_bytes().startswith(b"Existing rules.\r\n"))
        self.assertIn("// next", (self.home / ".pi/agent/extensions/skill-guard.js").read_text(encoding="utf-8"))
        backup = Path(result["receipt"]).parent
        self.assertEqual(host.manifest(host.read_folder(backup / "previous-skill"))[1], old)
        record = json.loads(Path(result["receipt"]).read_bytes())
        self.assertIn(str(self.home / ".codex/AGENTS.md"), record["created_files"])
        self.assertTrue(record["previous_receipt"])
        again = host.preview(host.plan(self.home, "d" * 40))
        self.assertEqual((again["changes"], again["links"], again["update_from"]), ([], [], None))

    def test_update_keeps_the_python_used_by_existing_hooks(self):
        other = self.home / ("python3" + Path(sys.executable).suffix)
        link_file(other, sys.executable)
        with patch.object(host.sys, "executable", str(other)):
            p = self.plan()
        self.assertNotIn(self.settings, [path for path, (a, b, _) in p["writes"].items() if a != b])

    def test_edited_files_stop_an_update(self):
        for rel in (".codex/AGENTS.md", ".pi/agent/extensions/skill-guard.js",
                    ".agents/skills/skill-guard/SKILL.md", ".skill-guard/routing/check.py"):
            path = self.home / rel
            data = path.read_bytes()
            path.write_bytes(data.replace(b"skill", b"other", 1).replace(b"Skill Guard first", b"nothing", 1))
            with self.subTest(rel=rel), self.assertRaises(host.Refused):
                self.plan()
            path.write_bytes(data)

    def test_older_or_same_version_is_refused(self):
        for value in ("0.0.1", self.p["version"]):
            self.version(value)
            doc = self.next / "skills/skill-guard/SKILL.md"
            put(doc, doc.read_text(encoding="utf-8") + "\nChanged.\n")
            with self.subTest(version=value), self.assertRaises(host.Refused):
                self.plan()

    def test_no_receipt_no_update(self):
        for path in (self.home / host.STATE).glob("setup-*/receipt.json"):
            path.unlink()
        with self.assertRaises(host.Refused):
            self.plan()

    def test_failed_update_restores_everything(self):
        p = self.plan()
        before = {path: path.read_bytes() for path in p["writes"]}
        original = host.replace

        def fail(path, *args):
            if path.name == "global_rules.md" and args[0] == POLICY:
                raise OSError("simulated interruption")
            return original(path, *args)

        with patch.object(host, "replace", fail), self.assertRaises(OSError):
            host.apply(p)
        self.assertEqual(before, {path: path.read_bytes() for path in p["writes"]})
        self.assertEqual(host.manifest(host.read_folder(p["canonical"]))[1], self.p["release"]["digest"])
