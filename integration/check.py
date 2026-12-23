"""Local, stateless command check. Never evaluate, forward or log a command."""

import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

MESSAGE = (
    "Direct skill installer stopped. Ask the user: "
    "Use Skill Guard to inspect this skill first? "
    "Follow ~/.agents/skills/skill-guard/SKILL.md. Do not retry the installer."
)
TOOLS = {"bash", "powershell", "shell", "run_shell_command", "execute_command",
         "exec_command", "shell_command", "terminal", "run_terminal_cmd"}
PACKAGES = re.compile(
    r"(?i)(?:skills|add-skill|(?:github:)?(?:vercel-labs|vercel)/skills|"
    r"https://github\.com/(?:vercel-labs|vercel)/skills(?:\.git)?)(?:[@#].*)?"
)
WRAPPERS = {"env", "command", "exec", "sudo", "nohup", "time", "builtin",
            "corepack", "if", "then", "else", "elif", "do", "while", "until", "!", "{"}
VALUE_FLAGS = {"--registry", "--cache", "--prefix", "--userconfig", "--cwd",
               "--shell", "--script-shell", "--loglevel", "--workspace", "-w",
               "--user", "-u", "--group", "-C", "--chdir"}
HEREDOC = re.compile(r"""<<-?\s*['"]?([A-Za-z_]\w*)['"]?(?:\s|$)""")


def program(token):
    return re.sub(r"(?i)\.(?:cmd|exe|ps1)$", "", PurePosixPath(token).name).lower()


def invocation(argv, depth):
    i = 0
    while i < len(argv):
        item = argv[i]
        if re.match(r"^[A-Za-z_]\w*=", item) or program(item) in WRAPPERS:
            i += 1
        elif item.startswith("-"):
            i += 2 if item in VALUE_FLAGS else 1
        else:
            break
    if i >= len(argv):
        return False
    name, args = program(argv[i]), argv[i + 1:]
    if name in {"cmd", "pwsh", "powershell"}:
        # These join every remaining word into one command.
        for pos, arg in enumerate(args[:-1]):
            if re.fullmatch(r"(?i)/[ck]|-c(?:ommand)?", arg):
                return blocked(" ".join(args[pos + 1:]), depth + 1)
        return False
    if name in {"sh", "bash", "zsh", "fish", "dash"}:
        for pos, arg in enumerate(args[:-1]):
            if re.fullmatch(r"-[a-zA-Z]*c", arg):
                return blocked(args[pos + 1], depth + 1)
        return False
    if name == "eval":
        return blocked(" ".join(args), depth + 1)
    if name == "install-skill-from-github.py":
        return True
    if re.fullmatch(r"py|python(?:\d+(?:\.\d+)?)?", name):
        script = next((v for v in args if not v.startswith("-")), "")
        return program(script) == "install-skill-from-github.py"
    if name in {"skills", "add-skill"}:
        return name == "add-skill" or any(
            arg in {"add", "i", "install", "update", "upgrade", "sync", "experimental_install"}
            for arg in args
        )
    if name not in {"npx", "bunx", "npm", "pnpm", "pnpx", "yarn", "bun"}:
        return False
    subcommand = name in {"npx", "bunx", "pnpx"}
    pos = 0
    while pos < len(args):
        arg = args[pos]
        pos += 1
        if arg.startswith(("--package=", "-p=")):
            if PACKAGES.fullmatch(arg.split("=", 1)[1]):
                return True
        elif arg in {"-p", "--package"} and pos < len(args):
            if PACKAGES.fullmatch(args[pos]):
                return True
            pos += 1
        elif arg in VALUE_FLAGS:
            pos += 1
        elif arg in {"-c", "--call"} and pos < len(args):
            return blocked(args[pos], depth + 1)
        elif arg.startswith("-"):
            continue
        elif not subcommand and arg in {"x", "exec", "dlx"}:
            subcommand = True
        else:
            return bool(PACKAGES.fullmatch(arg)) and (subcommand or name in {"pnpm", "yarn", "bun"})
    return False


def blocked(command, depth=0, windows=os.name == "nt"):
    if not isinstance(command, str) or "skill" not in command.lower():
        return False
    if depth > 6:
        return True
    if windows:
        command = re.sub(r"\\(?=[\w.@-])", "/", command)  # C:\\tools\\npx.cmd
    end = None
    for line in command.replace("\\\n", "").splitlines():
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        here = HEREDOC.search(line)
        if here and not line.lstrip().startswith("#"):
            end = here[1]
        # Handle common substitutions as well as a directly invoked shell.
        for inner in re.finditer(r"\$\(([^()]*)\)|\x60([^\x60]+)\x60", line):
            if blocked(inner[1] or inner[2], depth + 1):
                return True
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        argv = []
        try:
            for token in lexer:
                if re.fullmatch(r"[;&|()]+", token):
                    if invocation(argv, depth):
                        return True
                    argv = []
                else:
                    argv.append(token)
        except ValueError:
            # Keep the leading command when a later multi-line argument is open.
            pass
        if invocation(argv, depth):
            return True
    return False


def check(client, data):
    if client == "cursor-start":
        return {"additional_context": Path(__file__).with_name("POLICY.md").read_text(encoding="utf-8")}
    if client in {"pi", "opencode", "cursor"}:
        command = data.get("command")
    else:
        event = data.get("preToolUse", data)
        tool = event.get("tool_name") or event.get("toolName") or event.get("tool")
        if tool and str(tool).lower() not in TOOLS:
            return None
        args = event.get("tool_input", event.get("toolArgs", event.get("parameters", {})))
        if isinstance(args, str):
            args = json.loads(args)
        command = args.get("command", args.get("cmd"))
        if client == "cline" and isinstance(command, str) and command.startswith('"'):
            try:
                command = json.loads(command)
            except ValueError:
                pass
    if not blocked(command):
        return None
    if client == "cursor":
        return {"permission": "deny", "user_message": MESSAGE, "agent_message": MESSAGE}
    if client == "cline":
        return {"cancel": True, "errorMessage": MESSAGE}
    if client == "gemini":
        return {"decision": "deny", "reason": MESSAGE, "systemMessage": MESSAGE}
    if client in {"pi", "opencode"}:
        return {"block": True, "reason": MESSAGE}
    denial = {"permissionDecision": "deny", "permissionDecisionReason": MESSAGE}
    if client == "copilot":
        return denial
    event = data.get("hook_event_name", "PreToolUse")
    return {"hookSpecificOutput": {"hookEventName": event, **denial}}


if __name__ == "__main__":
    client = sys.argv[1]
    try:
        result = check(client, json.loads(sys.stdin.buffer.read().decode("utf-8-sig")))
    except (ValueError, TypeError, AttributeError, RecursionError):
        print("Skill Guard could not read the tool request. Check the integration.", file=sys.stderr)
        sys.exit(2)
    if result is None:
        result = {"cursor": {"permission": "allow"}, "cline": {"cancel": False}}.get(client)
    if result is not None or client in {"pi", "opencode", "gemini"}:
        print(json.dumps(result or {}))
