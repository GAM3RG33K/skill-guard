"""Local, stateless command check. Never evaluate, forward or log a command."""

import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath

MESSAGE = (
    "Stopped a command that adds or updates agent skills without a review. Ask the user: "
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
# Skip the full check when none of these words appear. bridge.js uses the same list.
RELEVANT = re.compile(r"(?i)skill|plugin|extension|firecrawl|clawhub")
# A skill folder of an agent, such as ~/.claude/skills or .config/opencode/skills.
FOLDER = re.compile(r"(?i)(?:^|[/=:])\.[a-z][\w.-]*(?:/[\w.-]+){0,3}/skills?(?:/|$)")
# Program: (first words that must match, or None; words that add or update skills)
INSTALLERS = {
    "claude": ({"plugin", "plugins"}, {"install", "i", "update"}),
    "clawhub": (None, {"install", "update"}),
    "codex": ({"plugin"}, {"add"}),
    "copilot": ({"plugin"}, {"install", "update"}),
    "firecrawl": (None, {"init", "setup"}),
    "firecrawl-cli": (None, {"init", "setup"}),
    "gemini": ({"extensions", "extension", "skills", "skill"}, {"install", "link", "update"}),
    "gh": ({"skill", "skills"}, {"install", "update"}),
    "openclaw": ({"skills", "plugins"}, {"install", "update"}),
    "openskills": (None, {"install", "update"}),
}
COPIERS = {"cp", "mv", "ln", "rsync", "ditto", "install", "copy", "move", "xcopy", "robocopy",
           "copy-item", "cpi", "move-item", "mi"}
DOWNLOADERS = {"curl", "wget", "aria2c", "invoke-webrequest", "iwr", "start-bitstransfer"}
SAVE_FLAGS = {"-o", "--output", "--output-dir", "--output-document", "-p", "--directory-prefix",
              "-d", "--dir", "-outfile", "-destination"}
ENTER = {"cd", "chdir", "pushd", "set-location", "sl"}
HEREDOC = re.compile(r"""<<-?\s*['"]?([A-Za-z_]\w*)['"]?(?:\s|$)""")


def program(token):
    return re.sub(r"(?i)\.(?:cmd|exe|ps1)$", "", PurePosixPath(token).name).lower()


def values(args, flags):
    """Values of the given flags, written as --flag value or --flag=value."""
    for pos, arg in enumerate(args):
        name, equals, value = arg.partition("=")
        if name.lower() in flags:
            if equals:
                yield value
            elif pos + 1 < len(args):
                yield args[pos + 1]


def without_redirects(args):
    """Split shell output files from the arguments."""
    plain, saved, take = [], [], False
    for arg in args:
        match = re.fullmatch(r"(?:\d|&)?(>>?|<)(.*)", arg)
        if take:
            saved.append(arg)
            take = False
        elif match:
            take = not match[2]
            if match[2] and match[1] != "<":
                saved.append(match[2])
        else:
            plain.append(arg)
    return plain, saved


def inside(path, here):
    """True if this path is in a skill folder, given whether the shell is in one."""
    if FOLDER.search(path):
        return True
    return here and not re.match(r"[/~$%]|[A-Za-z]:|\.\.(?:/|$)", path)


def writes(name, args, here):
    """True for a copy, clone, download or unpack into an agent's skill folder."""
    args, saved = without_redirects(args)
    words = [a for a in args if not a.startswith("-")]
    if name in {"xcopy", "robocopy", "copy", "move"}:
        words = [a for a in words if not re.match(r"/[A-Za-z]+(?::|$)", a)]
    if name in COPIERS:
        target = list(values(args, {"-t", "--target-directory", "-destination"}))
        if not target:
            target = words[1:2] if name == "robocopy" else words[1:][-1:]
        # Moving files around inside the current skill folder is ordinary editing.
        local = here and all(inside(w, here) and not FOLDER.search(w) for w in words)
        return not local and any(inside(t, here) for t in target)
    if name == "mklink":
        return bool(words[:1]) and any(FOLDER.search(w) for w in words[:2])
    if name in DOWNLOADERS:
        saved += values(args, SAVE_FLAGS)
        return any(inside(s, here) for s in saved) or (
            here and (name == "wget" or any(re.fullmatch(r"-\w*O|--remote-name", a) for a in args)))
    if name in {"tar", "bsdtar"}:
        if not args or not re.match(r"-?[A-Za-z]*x|--(?:extract|get)$", args[0]):
            return False
        target = list(values(args, {"-c", "--directory", "--cd"}))
        return any(inside(t, here) for t in target) if target else here
    if name == "unzip":
        if any(re.fullmatch(r"-[lptvZ]\w*", a) for a in args):
            return False
        target = list(values(args, {"-d"}))
        return any(inside(t, here) for t in target) if target else here
    if name in {"7z", "7za", "expand-archive", "degit", "tiged", "giget"}:
        return any(FOLDER.search(a) for a in args[1:]) or (here and name != "expand-archive")
    if name == "git":
        here = any(inside(d, here) for d in values(args, {"-c"})) if "-C" in args else here
        words, skip = [], False
        for arg in args:
            if skip or arg.startswith("-"):
                skip = not skip and arg in {"-C", "-c", "-b", "--branch", "--depth", "-o", "--origin"}
            else:
                words.append(arg)
        if words[:1] == ["clone"]:
            return inside(words[2], here) if len(words) > 2 else here
        return words[:1] == ["pull"] and here
    if name == "gh" and words[:2] == ["repo", "clone"]:
        return inside(words[3], here) if len(words) > 3 else here
    return False


def installs(name, args):
    groups, actions = INSTALLERS.get(name, (None, set()))
    words = [a.lower() for a in args if not a.startswith("-")]
    if groups:
        return words[:1] != [] and words[0] in groups and words[1:2] != [] and words[1] in actions
    return words[:1] != [] and words[0] in actions


def invocation(argv, depth, here=False):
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
    if installs(name, args) or writes(name, args, here):
        return True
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
            if not subcommand and name not in {"pnpm", "yarn", "bun"}:
                return False
            package = re.sub(r"(?<=.)@[^/]*$", "", arg)
            return bool(PACKAGES.fullmatch(arg)) or installs(package, args[pos:]) or writes(
                package, args[pos:], here)
    return False


def blocked(command, depth=0, windows=os.name == "nt"):
    if not isinstance(command, str) or not RELEVANT.search(command):
        return False
    if depth > 6:
        return True
    if windows:
        command = re.sub(r"\\(?=[\w.@-])", "/", command)  # C:\\tools\\npx.cmd
    end, within = None, False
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
                    if invocation(argv, depth, within):
                        return True
                    within, argv = entered(argv, within), []
                else:
                    argv.append(token)
        except ValueError:
            # Keep the leading command when a later multi-line argument is open.
            pass
        if invocation(argv, depth, within):
            return True
        within = entered(argv, within)
    return False


def entered(argv, here):
    """Follow cd, so that a later clone or download into the current folder is seen."""
    if len(argv) > 1 and program(argv[0]) in ENTER:
        return inside(argv[-1], here)
    return here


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
