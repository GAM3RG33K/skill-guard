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
            "corepack", "if", "then", "else", "elif", "do", "while", "until", "!", "{", "}",
            "wsl", "start", "%", "foreach-object", "foreach", "try", "catch", "finally"}
VALUE_FLAGS = {"--registry", "--cache", "--prefix", "--userconfig", "--cwd",
               "--shell", "--script-shell", "--loglevel", "--workspace", "-w",
               "--user", "-u", "--group", "-C", "--chdir"}
# Skip the full check when none of these words appear. bridge.js uses the same list.
RELEVANT = re.compile(
    r"(?i)skill|skild|plugin|extension|firecrawl|clawd?hub|ctx7|rulesync|bmad|playbooks|"
    r"\b(?:axm|pi|agents)\s+(?:install|sync)|agents-dev")
# A skill folder of an agent, such as ~/.claude/skills or .config/opencode/skills.
FOLDER = re.compile(r"(?i)(?:^|[/=:])\.[a-z][\w.-]*(?:/[\w.-]+){0,3}/skills?(?:/|$)")
# Program: (first words that must match, or None; words that add or update skills)
INSTALLERS = {
    "@agents-dev/cli": (None, {"sync"}),
    "agents": (None, {"sync"}),
    "axm": (None, {"install"}),
    "bmad-method": (None, {"install", "update", ""}),
    "claude": ({"plugin", "plugins"}, {"install", "i", "update"}),
    "claude-plugins": (None, {"install"}),
    "clawdhub": (None, {"install", "update", "sync"}),
    "clawhub": (None, {"install", "update", "sync"}),
    "codex": ({"plugin"}, {"add"}),
    "copilot": ({"plugin"}, {"install", "update"}),
    "ctx7": (None, {"setup"}),
    "firecrawl": (None, {"init", "setup"}),
    "firecrawl-cli": (None, {"init", "setup"}),
    "gemini": ({"extensions", "extension", "skills", "skill"}, {"install", "link", "update"}),
    "gh": ({"skill", "skills"}, {"install", "update"}),
    "openclaw": ({"skills", "plugins"}, {"install", "update"}),
    "pi": (None, {"install"}),
    "rulesync": (None, {"fetch", "install"}),
    "skild": (None, {"install", "add", "update", "sync"}),
}
# Tools that are not in the list still say what they do, as in: some-tool skills update
SKILL = re.compile(r"(?:agent-|claude-)?skills?")
ADDING = {"add", "install", "i", "sync", "update", "upgrade", "import", "link", "get", "setup",
          "fetch", "pull"}
JOINED = re.compile(r"(?:agent-)?skills?[:-](?:add|install|sync|update|upgrade|setup)|"
                    r"(?:add|install|sync|update|upgrade|setup)[:-](?:agent-)?skills?")
READING = {"list", "ls", "search", "find", "info", "show", "view", "help", "validate", "lint",
           "check", "version", "create", "new", "doctor", "test"}
# Programs where these words are ordinary file, package or target names, as in: git add skills
ORDINARY = {
    "ag", "apk", "apt", "apt-get", "awk", "brew", "cargo", "cat", "choco", "composer", "conda",
    "diff", "dir", "dnf", "docker", "du", "echo", "find", "gem", "get-childitem", "get-content",
    "git", "go", "grep", "head", "just", "kubectl", "ls", "make", "mkdir", "pacman", "pip", "pip3",
    "poetry", "printf", "rg", "rm", "rmdir", "scoop", "sed", "sort", "stat", "tail", "task",
    "test", "touch", "tree", "type", "uv", "wc", "winget", "write-host", "write-output", "yum",
}
COPIERS = {"cp", "mv", "ln", "rsync", "ditto", "install", "copy", "move", "xcopy", "robocopy",
           "copy-item", "cpi", "move-item", "mi"}
DOWNLOADERS = {"curl", "wget", "aria2c", "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
               "start-bitstransfer"}
SAVE_FLAGS = {"-o", "--output", "--output-dir", "--output-document", "-p", "--directory-prefix",
              "-d", "--dir", "-outfile", "-destination"}
RUNNERS = {"npx", "bunx", "npm", "pnpm", "pnpx", "yarn", "bun"}
ENTER = {"cd", "chdir", "pushd", "set-location", "sl"}
LINKS = {"junction", "symboliclink", "hardlink"}
UV_FLAGS = {"--from", "--with", "--with-editable", "--with-requirements", "--python", "-p", "--index",
            "--index-url", "--extra-index-url", "--default-index", "--spec", "--pip-args", "--project",
            "--directory", "--group", "--extra", "--env-file"}
# Code given to an interpreter on the command line or as a here-document.
CODE_NAME = r"(?:^|[\s;&|(/\"'])(?:python[\d.]*|py|node|nodejs|bun|deno|ruby)(?:\.exe)?[\"']?"
CODE = re.compile(r"(?i)" + CODE_NAME + r"(?:\s+[^\s\"';|&]+)*?\s+(?:-\w*[cep]|--eval|--print|eval)\s*([\"'])")
CODE_INPUT = re.compile(r"(?i)" + CODE_NAME + r"(?:\s+-\S*)*\s*<<")
SHELL_INPUT = re.compile(r"(?:^|[\s;&|(/])(?:ba|z|da)?sh(?:\s+-\S*)*\s*<<")
PLACES = re.compile(
    r"(?i)\b(copytree|copy2?|copyfile|move|rename|os\.replace|symlink|symlink_to|hardlink_to|"
    r"extractall|unpack_archive|urlretrieve|cp|cpSync|copyFile(?:Sync)?|symlinkSync|renameSync|"
    r"ExtractToDirectory|DownloadFile|CreateSymbolicLink)\s*\(")
RUNS = re.compile(
    r"\b(?:run|call|check_call|check_output|Popen|popen|system|exec|execSync|spawn|spawnSync|"
    r"execFile|execFileSync|execa)\s*\(")
DOTNET = re.compile(r"(?i)::(?:ExtractToDirectory|CreateSymbolicLink|Copy|Move)\s*\(|\.DownloadFile\s*\(")
STRING = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)'|\x60([^\x60]*)\x60")
ASSIGN = re.compile(r"(?m)(?:^|[;{(]|\b(?:const|let|var)\s)\s*([A-Za-z_]\w*)\s*=\s*([^=;\n][^;\n]*)")
SHELL_ASSIGN = re.compile(
    r"(?m)(?:^|[;&|]|\bexport\s)\s*(?:\$(?:env:)?([A-Za-z_]\w*)\s*=\s*|([A-Za-z_]\w*)=)"
    r"(\"[^\"\n]*\"|'[^'\n]*'|[^\s;&|]+)")
HEREDOC = re.compile(r"""<<-?\s*['"]?([A-Za-z_]\w*)['"]?(?:\s|$)""")


def program(token):
    return re.sub(r"(?i)\.(?:cmd|exe|ps1)$", "", PurePosixPath(token).name).lower()


def values(args, flags):
    """Values of the given flags, written as --flag value, --flag=value or -Flag:value."""
    for pos, arg in enumerate(args):
        name, equals, value = re.fullmatch(r"(?s)(-[^=:]*)([=:]?)(.*)|.*", arg).groups("")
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


def same_skill(source, target):
    """True when both paths are in one skill, which is ordinary editing."""
    found = [re.match(r"(?i)(.*/skills?/[^/]+)/", p) for p in (source, target)]
    return all(found) and found[0][1] == found[1][1]


def new_link(args, here):
    """PowerShell: New-Item -ItemType Junction -Path <link> -Target <folder>"""
    if not any(re.split("[:=]", a)[-1].lower() in LINKS for a in args):
        return False
    source = {"-target", "-value"}
    places = list(values(args, {"-path", "-literalpath"}))
    skip = {*values(args, source), *values(args, {"-itemtype", "-type"})}
    words = [a for a in args if not a.startswith("-") and a not in skip]
    if any(FOLDER.search(w) for w in places + words):
        return True
    return here and all(inside(p, here) for p in places)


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
        one = len(words) == 2 and same_skill(*words)
        return not local and not one and any(inside(t, here) for t in target)
    if name in {"new-item", "ni"}:
        return new_link(args, here)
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
        if words[:2] == ["submodule", "add"]:
            return inside(words[3], here) if len(words) > 3 else here
        if words[:2] == ["subtree", "add"]:
            return any(inside(p, here) for p in [*values(args, {"--prefix", "-p"})])
        return words[:1] == ["pull"] and here
    if name == "gh" and words[:2] == ["repo", "clone"]:
        return inside(words[3], here) if len(words) > 3 else here
    return False


def installs(name, args, package=False):
    """True when a tool adds or updates skills. A request for help is allowed."""
    words = [a.lower() for a in args if not a.startswith("-")]
    if any(a in {"--help", "-h", "--version"} for a in args) or words[:1] == ["help"]:
        return False
    short = name.rsplit("/", 1)[-1] if package else name
    first, second = (words + ["", ""])[:2]
    groups, actions = INSTALLERS.get(name) or INSTALLERS.get(short) or (None, set())
    if groups and first in groups and second in actions or not groups and first in actions:
        return True
    if short in ORDINARY or not re.fullmatch(r"[\w@-]+", short):
        return False
    for one, two in zip(words[:2], words[1:3]):
        if SKILL.fullmatch(one) and two in ADDING or one in ADDING and SKILL.fullmatch(two):
            return True
    if JOINED.fullmatch(first) or JOINED.fullmatch(short):
        return True
    if "skill" in short and first in ADDING:
        return True
    # A package such as @owner/skills usually installs its skills right away.
    maker = re.match(r"(?:create|new|init)-", short)
    return package and not maker and bool(re.search(r"(?:^|-)skills?$", short)) and first not in READING


def from_package(package, args, depth, here):
    """True when a downloaded package, run by npx or a similar tool, adds skills."""
    if PACKAGES.fullmatch(package):
        return True
    package = re.sub(r"(?<=.)@[^/]*$", "", package).lower()
    return installs(package, args, True) or writes(package, args, here)


def invocation(argv, depth, here=False):
    while argv[-1:] == ["}"]:
        argv = argv[:-1]
    i = 0
    while i < len(argv):
        item = argv[i]
        if re.match(r"^[A-Za-z_]\w*=", item) or program(item) in WRAPPERS:
            i += 1
        elif item.startswith("-") or re.fullmatch(r"/[A-Za-z]+", item) and i and argv[i - 1][:1] != "-":
            i += 2 if item in VALUE_FLAGS or item in {"-d", "--distribution"} else 1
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
    if name in {"start-process", "saps"}:
        return blocked(" ".join(a for a in args if not a.startswith("-")), depth + 1)
    if name in {"eval", "invoke-expression", "iex"}:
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
    if writes(name, args, here):
        return True
    if name in {"uvx", "pipx", "uv", "deno"}:
        return other_runner(name, args, depth, here)
    if name not in RUNNERS and installs(name, args):
        return True
    if name not in RUNNERS:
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
            if not subcommand:  # A script of this project, or a program that it already has
                if arg == "run" or JOINED.fullmatch(arg):
                    return False
                return bool(PACKAGES.fullmatch(arg)) or installs(arg, args[pos:]) or writes(
                    arg, args[pos:], here)
            return from_package(arg, args[pos:], depth, here)
    return False


def other_runner(name, args, depth, here):
    """uvx, uv tool run, uv run, pipx run and deno run"""
    pos, words = 0, []
    if name != "uvx":
        need = {"uv": (["tool", "run"], ["run"]), "pipx": (["run"],), "deno": (["run"],)}[name]
        for start in need:
            if args[:len(start)] == start:
                pos, words = len(start), start
                break
        else:
            return False
    while pos < len(args) and args[pos].startswith("-"):
        flag = args[pos]
        if flag.startswith(("--from=", "--spec=")) and PACKAGES.fullmatch(flag.split("=", 1)[1]):
            return True
        if flag in {"--from", "--spec"} and PACKAGES.fullmatch("".join(args[pos + 1:pos + 2])):
            return True
        pos += 2 if name != "deno" and flag in UV_FLAGS else 1
    if pos >= len(args):
        return False
    if name == "uv" and words == ["run"]:
        return invocation(args[pos:], depth, here)
    if name == "deno" and not args[pos].startswith("npm:"):
        return False
    return from_package(re.sub(r"^npm:/?", "", args[pos]), args[pos + 1:], depth, here)


def call_arguments(code, start):
    """Split the arguments of a call. Quotes and nested brackets are kept whole."""
    code = code[:start + 2000]
    parts, level, pos, begin = [], 0, start, start
    while pos < len(code):
        char = code[pos]
        text = STRING.match(code, pos)
        if text:
            pos = text.end()
            continue
        if char in "([{":
            level += 1
        elif char in ")]}":
            if not level:
                break
            level -= 1
        elif char == "," and not level:
            parts.append(code[begin:pos])
            begin = pos + 1
        pos += 1
    return [p for p in parts + [code[begin:pos]] if p.strip()]


def literals(text):
    return [m[1] or m[2] or m[3] or "" for m in STRING.finditer(text)]


def code_installs(code, depth):
    """True when code for another interpreter puts files into a skill folder or runs an installer."""
    names = {}
    for match in ASSIGN.finditer(code):
        names.setdefault(match[1], match[2])

    def full(text):
        for _ in range(3):
            text = re.sub(r"(?<![\w.\"'])[A-Za-z_]\w*(?!\w|\s*\(|\s*=[^=]|[\"'])",
                          lambda m: names.get(m[0], m[0]), text[:4000])
        return text

    def place(text):
        path = re.sub(r"[\\/]+", "/", "/".join(literals(full(text))))
        return path if FOLDER.search(path) else ""

    for call in PLACES.finditer(code):
        name, args = call[1].lower(), call_arguments(code, call.end())
        named = [a.split("=", 1)[1] for a in args if re.match(r"\s*(?:dst|path|extract_dir|filename)\s*=", a)]
        if name in {"symlink_to", "hardlink_to"}:
            line = code[:call.start()].rsplit("\n", 1)[-1]
            source, target = "", re.split(r";|:\s", line)[-1]
        elif name == "createsymboliclink":
            source, target = "", "".join(args[:1])
        else:
            source, target = (args[0], args[1]) if len(args) > 1 else ("", "".join(args[:1]))
        target = named[0] if named else target
        if place(target) and not same_skill(place(source), place(target)):
            return True
    for call in RUNS.finditer(code):
        words = literals(full(" ".join(call_arguments(code, call.end())[:2])))
        if words and (blocked(words[0], depth + 1) or blocked(shlex.join(words), depth + 1)):
            return True
    return False


def inline_code(command, depth):
    command = re.sub(r"(?ms)<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?([^\n]*)\n.*?^\s*\1$", r"\2", command)
    for match in CODE.finditer(command):
        quote, pos = match[1], match.end()
        while pos < len(command) and command[pos] != quote:
            pos += 2 if quote == '"' and command[pos] == "\\" else 1
        code = command[match.end():pos]
        if code_installs(re.sub(r"\\([\"$\x60])", r"\1", code) if quote == '"' else code, depth):
            return True
    return bool(DOTNET.search(command)) and code_installs(command, depth)


def with_values(command):
    """Fill in variables that hold a skill folder, and join the parts of Join-Path."""
    command = re.sub(r"(?i)\(\s*Join-Path\s+[\"']?([^\s\"'()]+)[\"']?\s+[\"']?([^\s\"'()]+)[\"']?\s*\)",
                     lambda m: m[1] + "/" + m[2], command)
    for match in SHELL_ASSIGN.finditer(command):
        name, value = match[1] or match[2], match[3].strip("\"'")
        if FOLDER.search(value.replace("\\", "/")):
            command = re.sub(r"(?i)\$(?:env:)?(?:" + name + r"\b|\{" + name + r"\})(?!\s*=)",
                             lambda _: value, command)
    return command


def blocked(command, depth=0, windows=os.name == "nt"):
    if not isinstance(command, str) or not RELEVANT.search(command):
        return False
    if depth > 6:
        return True
    if windows:
        command = re.sub(r"\\(?=[\w.@-])", "/", command)  # C:\\tools\\npx.cmd
        command = command.replace("\x60\r\n", " ").replace("\x60\n", " ")
    command = with_values(command)
    if not depth and inline_code(command, depth):
        return True
    end, within, body, reader = None, False, [], None
    for line in command.replace("\\\n", "").splitlines():
        if end is not None:
            if line.strip() != end:
                body.append(line)
                continue
            if reader and reader("\n".join(body), depth + 1):
                return True
            end = None
            continue
        here = HEREDOC.search(line)
        if here and not line.lstrip().startswith("#"):
            end, body = here[1], []
            reader = code_installs if CODE_INPUT.search(line) else (
                blocked if SHELL_INPUT.search(line) else None)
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


def session(client, home):
    """At the start of a session, tell about skills that were added without a review."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("watch", Path(__file__).with_name("watch.py"))
        watch = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(watch)
        person, agent = watch.notice(home) or ("", "")
    except Exception:  # A notice must never break a session.
        person = agent = ""
    if client == "cursor-start":  # This text is also how Cursor gets the policy.
        policy = Path(__file__).with_name("POLICY.md").read_text(encoding="utf-8")
        return {"additional_context": policy + ("\n" + agent if agent else "")}
    if not agent:
        return None
    if client == "copilot-start":
        return {"additionalContext": agent}
    if client == "pi-start":
        return {"message": person}
    return {"systemMessage": person,
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": agent}}


def check(client, data):
    if client.endswith("-start"):
        return session(client, Path.home())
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
