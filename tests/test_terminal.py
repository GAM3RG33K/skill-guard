"""The check for typed commands, in real shells. A harmless stand-in replaces every installer."""

import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from commands import ORDINARY_WORK, OTHER_WAYS, WINDOWS_WAYS
from support import WINDOWS, put
from test_integration import REV, ROOT, check, host
import terminal

LINE = "npx skills add owner/repo"


class Shell:
    """Type into a shell the way a person does."""

    def __init__(self, argv, env, home):
        import pty
        self.pid, self.file = pty.fork()
        if not self.pid:
            os.chdir(home)
            os.execve(argv[0], argv, env)
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self.file, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        self.seen = ""

    def read(self, wait):
        import select
        if not select.select([self.file], [], [], wait)[0]:
            return False
        try:
            data = os.read(self.file, 65536)
        except OSError:
            return False
        # Some shells ask the terminal for its position or type and wait for the answer.
        for _ in range(data.count(b"\x1b[6n")):
            os.write(self.file, b"\x1b[1;1R")
        if b"\x1b[c" in data or b"\x1b[0c" in data:
            os.write(self.file, b"\x1b[?62c")
        self.seen += data.decode("utf-8", "replace")
        return bool(data)

    def wait(self, text, seconds=15):
        until = time.monotonic() + seconds
        while text not in self.seen:
            if time.monotonic() > until:
                raise AssertionError(f"{text!r} not seen in {self.seen[-1500:]!r}")
            self.read(0.2)
        before, self.seen = self.seen.split(text, 1)
        return before

    def type(self, text):
        while self.read(0.3):
            pass  # Type after the shell is done drawing.
        os.write(self.file, text.encode())

    def close(self):
        os.kill(self.pid, signal.SIGKILL)
        os.close(self.file)  # First, because macOS waits for unread output.
        os.waitpid(self.pid, 0)


@unittest.skipIf(WINDOWS, "Needs a Unix terminal")
class Typed(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "Sample Person"
        (self.home / "bin").mkdir(parents=True, mode=0o700)
        self.home.chmod(0o700)
        for name in ("npx", "pbcopy", "xclip", "wl-copy", "xsel"):
            tool = self.home / "bin" / name
            put(tool, "#!/bin/sh\necho \"stand-in ran: $*\"\n" if name == "npx" else "#!/bin/sh\nexit 1\n")
            tool.chmod(0o700)
        for name in (".zshrc", ".bashrc", ".bash_profile"):
            put(self.home / name, "alias mine=true\n")
        (self.home / ".config/fish").mkdir(parents=True)
        (self.home / ".claude").mkdir()
        self.result = host.apply(host.plan(self.home, REV, terminal=True))
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/bin:/usr/bin:/bin", "TERM": "xterm",
                    "LANG": "en_US.UTF-8", "HISTFILE": str(self.home / "history")}

    def start(self, argv, **env):
        shell = Shell(argv, dict(self.env, **env), self.home)
        self.addCleanup(shell.close)
        if "pwsh" in argv[0]:
            shell.wait("PS ", 40)
        shell.type("echo rea''dy\r")
        shell.wait("ready", 30)
        return shell

    def talk(self, argv):
        shell = self.start(argv)
        with self.subTest("ordinary command"):
            shell.type("npx prettier x\r")
            shell.wait("stand-in ran: prettier x")
        with self.subTest("help for a related command"):
            shell.type("npx some-tool skills list\r")
            shell.wait("stand-in ran: some-tool skills list")
        with self.subTest("cancel"):
            shell.type(LINE + "\r")
            shell.wait("without a review")
            shell.wait("> ")
            shell.type("\r")
            self.assertNotIn("stand-in", shell.wait("Canceled"))
        shell.type("\x15")  # Clear the line that was put back.
        with self.subTest("still works"):
            shell.type("echo a''live\r")
            self.assertNotIn("stand-in", shell.wait("alive"))
        with self.subTest("typed phrase"):
            shell.type(LINE + "\r")
            shell.wait("> ")
            shell.type("x\r")
            shell.wait("press Enter to cancel")
            shell.wait("> ")
            shell.type("Install  without revieq\x7fw\r")
            shell.wait("stand-in ran: skills add owner/repo")
        with self.subTest("review"):
            shell.type(LINE + "\r")
            shell.wait("> ")
            shell.type("r\r")
            self.assertNotIn("stand-in", shell.wait("Command: " + LINE))

    def test_zsh(self):
        path = shutil.which("zsh", path="/bin:/usr/bin")
        if not path:
            self.skipTest("No zsh")
        self.talk([path, "-i"])

    def bash(self):
        for path in ("/opt/homebrew/bin/bash", "/usr/local/bin/bash", "/usr/bin/bash", "/bin/bash"):
            if os.path.exists(path):
                out = subprocess.run([path, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True)
                if int(out.stdout) >= 4:
                    return path
        self.skipTest("No bash 4")

    def test_bash(self):
        self.talk([self.bash(), "-i"])

    def test_bash_with_vi_keys(self):
        put(self.home / ".bashrc", "set -o vi\n" + (self.home / ".bashrc").read_text(encoding="utf-8"))
        self.talk([self.bash(), "-i"])

    def test_fish(self):
        path = shutil.which("fish")
        if not path:
            self.skipTest("No fish")
        self.talk([path, "-i"])

    def test_powershell(self):
        path = os.environ.get("SKILL_GUARD_PWSH") or shutil.which("pwsh")
        if not path:
            self.skipTest("No PowerShell")
        text = (ROOT / "integration/terminal.ps1").read_text(encoding="utf-8")
        for mark, value in [("__WORDS__", host.WORDS), ("__PYTHON__", sys.executable),
                            ("__TERMINAL__", str(self.home / host.ROUTING / "terminal.py"))]:
            text = text.replace(mark, host.quoted("terminal.ps1", value))
        script = self.home / "terminal.ps1"
        script.write_text(text, encoding="utf-8-sig")
        self.talk([path, "-NoLogo", "-NoProfile", "-NoExit", "-Command", f". '{script}'"])

    def test_start_files_load_cleanly_in_every_shell(self):
        for path, flags in [("/bin/bash", ["-i"]), ("/bin/bash", ["-l", "-i"]), ("/bin/zsh", ["-i"])]:
            if os.path.exists(path):
                out = subprocess.run([path, *flags, "-c", "echo fine"], env=self.env, cwd=self.home,
                                     capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                                     start_new_session=True)
                self.assertEqual(out.stdout.strip(), "fine")
                self.assertNotIn("skill", out.stderr.lower())

    def ask(self, line, **env):
        return subprocess.run([sys.executable, "-I", "-S", "-B", str(self.home / host.ROUTING / "terminal.py")],
                              input=line, text=True, capture_output=True, timeout=20, start_new_session=True,
                              env=dict(self.env, **env))

    def test_nobody_to_ask_means_stop(self):
        for env in ({}, {"CLAUDECODE": "1"}):
            out = self.ask(LINE, **env)
            self.assertEqual((out.returncode, out.stdout), (3, ""))
            self.assertIn("Ask the user", out.stderr)
        self.assertEqual(self.ask("npx skills-helper").returncode, 0)

    def test_agent_never_sees_the_menu(self):
        path = self.bash()
        shell = self.start([path, "-i"], CLAUDECODE="1")
        shell.type(LINE + "\r")
        self.assertNotIn("stand-in", shell.wait("Do not retry the installer"))
        shell.type("echo a''live\r")
        self.assertNotIn("> R", shell.wait("alive"))


class Answers(unittest.TestCase):
    class Screen:
        def __init__(self, keys):
            self.keys, self.text = list(keys), ""

        def key(self, wait):
            return self.keys.pop(0) if self.keys else None

        def write(self, text):
            self.text += text

    def ask(self, keys):
        screen = self.Screen(keys)
        with patch.object(terminal, "copy", lambda text: True):
            return terminal.ask(LINE, screen), screen.text

    def test_only_the_full_phrase_installs(self):
        self.assertEqual(self.ask("INSTALL without  review\r")[0], terminal.RUN)
        for keys in ("", "\r", "\x03", "\x1b", "i\r", "y\ry\ry\r", "install\r\r", "install without review",
                     "install without review\x03", "r\r"):
            with self.subTest(keys=keys):
                self.assertEqual(self.ask(keys)[0], terminal.STOP)

    def test_request_is_one_plain_line(self):
        text = terminal.request("npx skills add o/r\n\x1b]52;c;x\x07 \u202e")
        self.assertTrue(text.isascii() and text.isprintable())

    def test_every_stopped_command_starts_the_check(self):
        for cmd in OTHER_WAYS + WINDOWS_WAYS + [LINE, "claude plugin install x", "pi install npm:x"]:
            self.assertTrue(re.search(host.WORDS, cmd.lower()), cmd)


if __name__ == "__main__":
    unittest.main()
