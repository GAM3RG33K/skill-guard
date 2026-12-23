"""Ask a person before a command typed in a terminal adds a skill.

The terminal files start this when Enter is pressed on a line that may add a skill.
The line arrives on stdin. Exit 0 runs it. Exit 3 stops it. Nothing is logged or sent.
"""

import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RUN, STOP = 0, 3
SECONDS = 30
SKIP = "install without review"
# Variables that agents set for their own commands. An agent must ask the user in the chat.
AGENTS = ("CLAUDECODE", "AI_AGENT", "GEMINI_CLI", "CURSOR_AGENT", "CODEX_SANDBOX", "CODEX_THREAD_ID",
          "COPILOT_CLI", "OPENCODE")
MENU = """
Skill Guard: this command adds or updates agent skills or plugins without a review.

  R      Review first. Copies a request for your agent.
  Enter  Cancel

To skip the review, type: install without review
"""


def load_check():
    spec = importlib.util.spec_from_file_location("check", Path(__file__).with_name("check.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Unix:
    def __init__(self):
        import termios
        self.termios = termios
        self.file = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        self.before = termios.tcgetattr(self.file)
        mode = termios.tcgetattr(self.file)
        mode[1] |= termios.OPOST | termios.ONLCR
        mode[3] &= ~(termios.ICANON | termios.ECHO | termios.ISIG)
        mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
        # Drop keys pressed earlier, so that a pasted line cannot answer the question.
        termios.tcsetattr(self.file, termios.TCSAFLUSH, mode)

    def write(self, text):
        os.write(self.file, text.encode())

    def key(self, wait):
        import select
        if not select.select([self.file], [], [], wait)[0]:
            return None
        return os.read(self.file, 1).decode("latin-1")

    def close(self):
        self.termios.tcsetattr(self.file, self.termios.TCSADRAIN, self.before)
        os.close(self.file)


class Windows:
    def __init__(self):
        import msvcrt
        self.keys = msvcrt
        with open("CONIN$", encoding="utf-8"):
            pass  # Fails when there is no console.
        self.out = open("CONOUT$", "w", encoding="utf-8")
        while msvcrt.kbhit():
            msvcrt.getwch()

    def write(self, text):
        self.out.write(text)
        self.out.flush()

    def key(self, wait):
        until = time.monotonic() + wait
        while not self.keys.kbhit():
            if time.monotonic() > until:
                return None
            time.sleep(0.03)
        return self.keys.getwch()

    def close(self):
        self.out.close()


def answer(screen):
    """One typed line, or None after a cancel key or a long silence."""
    text = ""
    while True:
        key = screen.key(SECONDS)
        if key is None or key in "\x03\x04\x1b":
            return None
        if key in "\r\n":
            screen.write("\n")
            return " ".join(text.lower().split())
        if key in "\x08\x7f":
            if text:
                text = text[:-1]
                screen.write("\b \b")
        elif key.isprintable() and len(text) < 60:
            text += key
            screen.write(key if key.isascii() else "?")


def request(command):
    line = re.sub(r"[^\x20-\x7e]+", " ", command).strip()[:500]
    return ("Use Skill Guard to review what this command would install. Do not run the command. "
            f"Show me the findings first. Command: {line}")


def copy(text):
    """Put the request on the clipboard with a tool of this system."""
    if os.name == "nt":
        tools = [["clip.exe"]]
    elif sys.platform == "darwin":
        tools = [["/usr/bin/pbcopy"]]
    else:
        tools = [["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
    for tool in tools:
        try:
            done = subprocess.run(tool, input=text.encode(), stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=3)
        except (OSError, subprocess.SubprocessError):
            continue
        if not done.returncode:
            return True
    return False


def ask(command, screen):
    screen.write(MENU)
    for _ in range(3):
        screen.write("> ")
        reply = answer(screen)
        if reply is None or reply == "":
            break
        if reply == SKIP:
            return RUN
        if reply in {"r", "review"}:
            text = request(command)
            copied = copy(text)
            screen.write(("Copied. Paste this" if copied else "Give this") + f" to your agent:\n\n  {text}\n\n")
            return STOP
        screen.write(f"Type R, or press Enter to cancel. To skip the review, type: {SKIP}\n")
    screen.write("\nCanceled. Nothing was installed.\n")
    return STOP


def main():
    check = load_check()
    command = sys.stdin.buffer.read(200_000).decode("utf-8-sig", "replace")
    if not check.blocked(command):
        return RUN
    if any(os.environ.get(name) for name in AGENTS):
        print(check.MESSAGE, file=sys.stderr)
        return STOP
    try:
        screen = Windows() if os.name == "nt" else Unix()
    except Exception:  # No terminal, so nobody can answer.
        print(check.MESSAGE, file=sys.stderr)
        return STOP
    try:
        return ask(command, screen)
    finally:
        screen.close()


if __name__ == "__main__":
    sys.exit(main())
