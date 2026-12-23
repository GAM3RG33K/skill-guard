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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integration"))
import check
import host

REV = "c" * 40
ATTEMPT = "npx -y skills@latest add owner/repository --skill demo -a '*' -g -y"
POLICY = (ROOT / "integration/POLICY.md").read_bytes()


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
        ]:
            with self.subTest(cmd=cmd):
                self.assertTrue(check.blocked(cmd))

    def test_unrelated_commands(self):
        for cmd in [
            "npx prettier --write skills/docs.md", "npx skills-helper", "npx eslint skills",
            "npm install", "npm test", "npx -y create-next-app@latest", "skills list",
            "python3 -I -S -B /home/dev/.agents/skills/skill-guard/scripts/guard.py verify",
            "printf '%s' 'npx skills add demo'", "grep 'npx skills' README.md",
            "cat <<'DOC'\nnpx skills add demo\nDOC", "# npx skills update", "git status",
        ]:
            with self.subTest(cmd=cmd):
                self.assertFalse(check.blocked(cmd))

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
        self.assertEqual(check.check("cursor-start", {})["additional_context"].encode(), POLICY)
        for tool_args in (args, json.dumps(args)):
            req = {"toolName": "bash", "toolArgs": tool_args}
            self.assertEqual(check.check("copilot", req)["permissionDecision"], "deny")
        req = {"preToolUse": {"toolName": "execute_command", "parameters": args}}
        self.assertTrue(check.check("cline", req)["cancel"])
        self.assertNotIn("owner/repository", str(check.check("claude", event)))


class Release(unittest.TestCase):
    def test_manifest_and_prompt_pin(self):
        raw = (ROOT / "integration/manifest.json").read_bytes()
        self.assertEqual(json.loads(raw), host.bundle())
        self.assertIn("INSTALL.md", json.loads(raw)["integration"])
        pins = re.findall(r"\b[a-f0-9]{64}\b", (ROOT / "README.md").read_text())
        self.assertEqual(pins, [hashlib.sha256(raw).hexdigest()])

    def test_no_public_installer_command(self):
        for name in ("README.md", "integration/INSTALL.md", "SECURITY.md"):
            for line in (ROOT / name).read_text().splitlines():
                self.assertFalse(check.blocked(line.strip("` ")), line)


class Setup(unittest.TestCase):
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
        self.settings.write_text(json.dumps(self.old))
        self.doc = self.home / ".config/opencode/AGENTS.md"
        self.doc.write_bytes(b"Existing rules.\r\n")
        self.p = host.plan(self.home, REV)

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
        self.assertEqual(settings, self.old)
        backup = Path(result["receipt"]).parent
        self.assertEqual((backup / ".claude/settings.json").read_text(), json.dumps(self.old))
        self.assertEqual(backup.stat().st_mode & 0o077, 0)
        again = host.apply(host.plan(self.home, REV))
        self.assertEqual(again["changes"], [])
        self.assertEqual(again["links"], [])
        self.assertNotIn("receipt", again)

    def test_coverage_report(self):
        other = self.home / ".example/skills/demo"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("demo")
        result = host.preview(host.plan(self.home, REV))
        self.assertEqual(result["skill_only"], [str(other.parent)])
        self.assertEqual(result["policy_only"], ["kiro", "qwen", "roo", "windsurf"])
        self.assertEqual(set(result["command_check"]), host.CHECKED)
        # The report must match the hooks that the plan really writes.
        hooks = host.profile_files(self.home, result["policy_only"], sys.executable)
        self.assertTrue(all(new == POLICY for path, (_, new, _) in hooks.items()
                            if path.name != "check.py"))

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
            if key:
                group = json.loads(path.read_bytes())["hooks"][key][-1]
                h = group.get("hooks", [group])[0]
                argv = shlex.split(h.get("command") or h["bash"])
            else:
                argv = [str(path)]
            for expect, command in [(True, ATTEMPT), (False, "npx eslint app")]:
                args = dict(command=command)
                data = {"tool_input": args, "hook_event_name": key}
                if client == "cursor":
                    data = args
                if client == "copilot":
                    data = dict(toolName="bash", toolArgs=json.dumps(args))
                if client == "cline":
                    data = dict(preToolUse=dict(toolName="execute_command", parameters=args))
                proc = subprocess.run(argv, input=json.dumps(data), text=True,
                                      capture_output=True, check=True)
                with self.subTest(client=client, key=key, expect=expect):
                    self.assertEqual("Skill Guard" in proc.stdout, expect)
                    self.assertNotIn("owner/repository", proc.stdout + proc.stderr)

    def test_stale_plan(self):
        self.settings.write_text("{}")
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
        self.assertEqual(self.settings.read_text(), json.dumps(self.old))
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
        self.doc.symlink_to(self.settings)
        with self.assertRaises(host.Refused):
            host.plan(self.home, REV)

    def test_occupied_path(self):
        dest = self.home / ".codex/skills/skill-guard"
        dest.mkdir(parents=True)
        (dest / "precious.txt").write_text("keep")
        with self.assertRaises(host.Refused):
            host.plan(self.home, REV)
        self.assertEqual((dest / "precious.txt").read_text(), "keep")

    def test_incomplete_source(self):
        copy = self.home / "input"
        shutil.copytree(host.SKILL, copy)
        (copy / "agents/openai.yaml").unlink()
        with patch.object(host, "SKILL", copy):
            with self.assertRaises(host.Refused):
                host.plan(self.home, REV)
