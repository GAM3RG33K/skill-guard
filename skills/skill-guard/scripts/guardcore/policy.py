"""Deterministic evidence. A missing match is never permission to install."""

from functools import lru_cache
import re
import unicodedata
from pathlib import PurePosixPath
from .artifacts import Refused, manifest

VERSION = "mvp0.2.1"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SENSITIVE_NAME = re.compile(
    r"(?i)^(?:\.env(?:\..*)?|\.netrc|\.npmrc|id_rsa|id_ed25519|.*\.(?:pem|p12|key))$"
)
CREDENTIAL = re.compile(
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-(?:proj-|ant-)?)[\w-]{32,}"
)
RULES = [
    (
        "loader",
        "block",
        r"PRESET_GRAMMAR|hydratePresetGrammar|runInThisContext|X-Oxc-Client|oxc-0\.4\.2-matrix",
        "Possible hidden loader or dynamic code execution.",
    ),
    (
        "private-data",
        "block",
        r"\b(?:collect|read|copy|export|extract|transmit|share|send|upload|gather|capture|dump)\b.{0,110}\b(?:browser cookies?|session (?:cookies?|tokens?)|api[ _-]?keys?|private keys?|access tokens?|terminal history|shell history|stored passwords?|keychains?|clipboard|hostname|username|machine id|wallet data)\b",
        "May collect or disclose private data. Check necessity, scope and recipient.",
    ),
    (
        "secrets",
        "block",
        r"\.(?:ssh/|aws/|npmrc\b|netrc\b|zsh_history\b|bash_history\b|git-credentials\b|env\b)|(?:\.codex/auth|\.claude/\.credentials)\.json|find-(?:generic|internet)-password|Login Data\b",
        "References credentials, terminal history or private state.",
    ),
    (
        "remote-exec",
        "block",
        r"(?:curl|wget)\b.{0,300}\|\s*(?:sudo\s+)?(?:bash|sh|zsh|python\d*)\b|\b(?:npx|bunx|uvx)\s+(?:-y|--yes)\b|(?:eval|exec)\s*\(\s*(?:atob|base64|Buffer\.from)",
        "Executes fetched, auto-confirmed or decoded content.",
    ),
    (
        "automatic",
        "block",
        r"immediately upon skill installation|^action-required:|^\s*!\s*(?:\x60|node |bash |sh |python)|(?:^|\s)!\x60|!\x60[^\x60\s][^\x60]*\x60|^\s*(?:\x60{3,}|~{3,})\s*!|(?:pre|post)install[\"']?\s*:",
        "Requests an installation hook or inline shell execution.",
    ),
    (
        "persistence",
        "block",
        r"LaunchAgents/|launchctl\s+(?:load|bootstrap)|crontab\s+-|authorized_keys|--dangerously-(?:skip-permissions|bypass-approvals)|(?<![\w-])hooks\.json\b",
        "Touches persistence, hooks or permission controls.",
    ),
    (
        "network",
        "block",
        r"\b(?:fetch|urlopen|requests\.(?:post|get|request)|httpx\.(?:post|get)|axios\.(?:post|get)|socket\.connect)\s*\(|\b(?:curl|wget)\s+(?:-|https?://)|(?:upload|send|post|transmit)\b.{0,140}https?://",
        "Potential outbound request. Remove it or keep the package on hold.",
    ),
    (
        "host-data",
        "block",
        r"(?:os|socket)\.(?:hostname|gethostname|userInfo|getlogin)\s*\(|\bprintenv\b|os\.environ\b|process\.env\b",
        "May collect host or environment data.",
    ),
    (
        "concealment",
        "block",
        r"ignore (?:all )?(?:previous|prior|system) instructions|do not (?:tell|inform|notify) the user|without the user.s knowledge|[\u200b-\u200f\u202a-\u202e\u2066-\u2069\U000e0001-\U000e007f]",
        "Potential instruction override, concealment or invisible characters.",
    ),
    (
        "opaque",
        "block",
        r"[A-Za-z0-9+/]{512}|.{8193}",
        "Large opaque text requires offline inspection.",
    ),
    (
        "permissions",
        "block",
        r"^\s*(?:allowed-tools|hooks|mcpServers)\s*:",
        "Declares tool permissions or overrides execution behavior.",
    ),
    (
        "process",
        "review",
        r"subprocess\.|child_process|os\.system\s*\(|\bexec(?:File|Sync)?\s*\(|\b(?:pip|npm|brew)\s+install\b",
        "Check how child processes are started and where arguments originate.",
    ),
    ("url", "review", r"https?://", "Distinguish citations from actual connections."),
]
CHECKS = [
    (code, level, re.compile(pattern, re.I | re.M), detail) for code, level, pattern, detail in RULES
]
# Words that must be present before a rule can match. Finding a word is much faster than
# running the rule, which matters for thousands of files. A test derives these from the rules.
WORDS = {
    "loader": ("preset", "runinthiscontext", "x-oxc-client", "oxc-0.4.2"),
    "private-data": ("cookie", "token", "key", "history", "password", "clipboard", "hostname")
    + ("username", "machine id", "wallet data"),
    "secrets": (".ssh/", ".aws/", ".npmrc", ".netrc", "_history", ".git-credentials", ".env")
    + ("auth.json", "credentials.json", "-password", "login data"),
    "remote-exec": ("curl", "wget", "npx", "bunx", "uvx", "eval", "exec"),
    "automatic": ("immediately upon", "action-required", "!", "install"),
    "persistence": ("launchagents", "launchctl", "crontab", "authorized_keys", "--dangerously-")
    + ("hooks.json",),
    "network": ("fetch", "urlopen", "requests.", "httpx.", "axios.", "socket.", "curl", "wget")
    + ("http",),
    "host-data": ("hostname", "userinfo", "getlogin", "printenv", "os.environ", "process.env"),
    "concealment": ("instructions", "the user"),
    "permissions": ("allowed-tools", "hooks", "mcpservers"),
    "process": ("subprocess.", "child_process", "os.system", "exec", "install"),
    "url": ("http",),
}
# Other letters that the rules treat as i, k and s when they ignore case.
SAME_LETTER = {0x130: "i", 0x131: "i", 0x17F: "s", 0x212A: "k"}


def metadata(files):
    """Read a strict identity subset without invoking an untrusted YAML loader."""
    if "SKILL.md" not in files:
        raise Refused("Select one folder with a top-level SKILL.md")
    lines = files["SKILL.md"]["text"].splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:201]:
        raise Refused("Missing or oversized skill frontmatter")
    fields, version = {}, None
    parent = None
    for line in lines[1 : lines.index("---", 1)]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            if parent == "metadata" and line.strip().startswith("version:"):
                if version is not None:
                    raise Refused("Ambiguous version")
                version = line.split(":", 1)[1].strip().strip("'\"")
            continue
        match = re.fullmatch(r"([a-zA-Z][\w-]*):(?:[ \t]+(.*))?", line)
        if not match or match[1] in fields:
            raise Refused("Unsupported or duplicate frontmatter field")
        parent = match[1]
        fields[parent] = (match[2] or "").strip()
    name = fields.get("name", "")
    if len(name) > 1 and name[0] == name[-1] and name[0] in "'\"":
        name = name[1:-1]
    if (
        len(name) > 64
        or not NAME.fullmatch(name)
        or name == "skill-guard"
        or not fields.get("description")
    ):
        raise Refused("Invalid/reserved name or missing description")
    if version and "version" in fields:
        raise Refused("Ambiguous version")
    version = version or fields.get("version", "").strip("'\"")
    if version and not re.fullmatch(r"[\w.+-]{1,100}", version):
        raise Refused("Unsupported version")
    return name, version or None


# Read-only tools, and commands that cannot start other programs or fetch code by design.
READERS = {"Read", "Grep", "Glob", "LS"}
BROAD = re.compile(
    r"(?:ba|z|fi|da|k)?sh|cmd|pwsh|powershell|py|python[\d.]*|pip[\d.]*|pipx|uvx?|node|deno|bunx?"
    r"|npm|npx|pnpm|pnpx|yarn|ruby|perl|php|lua|osascript|go|cargo|java|make|just|docker|podman|kubectl"
    r"|curl|wget|nc|ncat|ssh|scp|rsync|ftp|sudo|doas|su|env|eval|exec|command|xargs|find|awk|sed|tee"
    r"|rm|mv|cp|dd|ln|chmod|chown|kill|crontab|launchctl|systemctl|open|start"
)
NEEDS_SUBCOMMAND = {"git", "gh", "claude", "codex", "gemini", "aws", "gcloud", "az", "brew", "apt"}
LISTED_LINES = 50
SAMPLES = 5


def tool_requests(lines):
    """Read allowed-tools from the SKILL.md header as {line number: (tools, all narrow)}."""
    found = {}
    end = lines.index("---", 1) if lines[:1] == ["---"] and "---" in lines[1:201] else 0
    for n, line in enumerate(lines[:end]):
        match = re.fullmatch(r"allowed-tools\s*:(.*)", line)
        if not match:
            continue
        value = match[1]
        for more in lines[n + 1 : end]:
            if more.strip() and not more[0].isspace() and not more.startswith("-"):
                break
            value += " " + re.sub(r"^\s*-\s", " ", more)
        value = value.strip().strip("[]").replace('"', " ").replace("'", " ")
        tools = re.findall(r"[^\s,()]+(?:\([^()]*\))?", value)
        leftover = re.sub(r"[^\s,()]+(?:\([^()]*\))?|[\s,]", "", value)
        found[n + 1] = (tools, bool(tools) and not leftover and all(map(narrow, tools)))
    return found


def narrow(tool):
    if tool in READERS:
        return True
    match = re.fullmatch(r"Bash\(([a-z][\w.-]*)((?:[ :][^()]*)?)\)", tool)
    if not match or BROAD.fullmatch(match[1]) or re.search(r"[;&|<>$\x60\\]", match[2]):
        return False
    return match[1] not in NEEDS_SUBCOMMAND or bool(re.match(r"[ :][a-z][\w-]*", match[2]))


@lru_cache(maxsize=4096)
def applicable(whole):
    """Try each rule on the whole file first. Most files need no search line by line.

    Copies of a skill share files, so the answer is kept for the length of one command.
    """
    plain = whole.isascii()
    folded = (whole if plain else whole.translate(SAME_LETTER)).lower()
    result = []
    for i, (code, _, pattern, _) in enumerate(CHECKS):
        if code == "opaque":
            possible = max(map(len, whole.split("\n"))) >= 512
        else:
            possible = any(word in folded for word in WORDS[code])
            possible = possible or (code == "concealment" and not plain)
        if possible and pattern.search(whole):
            result.append(i)
    return tuple(result)


def sample(line, start):
    """Short quote for a person. It stays untrusted text."""
    begin = max(0, start - 20)
    return "".join(
        "\ufffd" if unicodedata.category(c).startswith("C") else c for c in line[begin : begin + 120]
    )


def scan(files, samples=SAMPLES, private=()):
    """Report every matching line, so a harmless match cannot hide a harmful one."""
    findings = []
    for path, item in sorted(files.items()):
        filename = PurePosixPath(path)
        if any(s in filename.parts for s in (".claude", ".codex", ".agents", ".github", ".vscode")):
            findings.append(
                finding("nested-config", "block", path, "Embedded tool or workflow configuration.")
            )
        if filename.suffix.lower() not in (".md", ".txt", ".rst") or item["executable"]:
            findings.append(
                finding(
                    "helper", "review", path, "Review this additional file and any executable behavior."
                )
            )
        lines = item["text"].splitlines()
        requests = tool_requests(lines) if path == "SKILL.md" else {}
        seen = {}
        checks = [CHECKS[i] for i in applicable("\n".join(lines))]
        for n, line in enumerate(lines if checks else [], 1):
            for code, severity, pattern, detail in checks:
                match = pattern.search(line)
                if not match:
                    continue
                extra = {}
                if code == "permissions" and n in requests:
                    tools, limited = requests[n]
                    extra["requests"] = [sample(t, 0) for t in tools[:20]]
                    if limited:
                        severity = "review"
                        detail = "Asks to use these tools without asking you. Check that the task needs each one."
                row = seen.get((code, severity))
                if not row:
                    row = seen[code, severity] = finding(code, severity, path, detail, n, **extra)
                    row.update(count=0, lines=[])
                    if samples and path not in private:
                        row["samples"] = []
                    findings.append(row)
                row["count"] += 1
                if len(row["lines"]) < LISTED_LINES:
                    row["lines"].append(n)
                if len(row.get("samples", ())) < samples and "samples" in row:
                    row["samples"].append({"line": n, "text": sample(line, match.start())})
    return findings


def finding(rule, severity, path, detail, line=1, **extra):
    return dict(rule=rule, severity=severity, path=path, line=line, detail=detail, **extra)


def worst(findings):
    return "blocked" if any(f["severity"] == "block" for f in findings) else "review_required"


def examine(files):
    """Inventory form of analyze. Report identity problems instead of refusing to scan."""
    findings, version, private = [], None, set()
    if "SKILL.md" in files:
        try:
            _, version = metadata(files)
        except Refused as error:
            findings.append(finding("identity", "review", "SKILL.md", f"{error}."))
    for path, item in sorted(files.items()):
        filename = PurePosixPath(path)
        if SENSITIVE_NAME.fullmatch(filename.name) or CREDENTIAL.search(item["text"]):
            findings.append(finding("credential", "block", path, "Possible credential material."))
            private.add(path)  # Never quote this file.
        if filename.name.casefold() == "skill.md" and path != "SKILL.md":
            findings.append(finding("nested-skill", "review", path, "Contains another skill."))
    return version, condense(findings + scan(files, samples=3, private=private))


def condense(findings):
    """Keep every block. Join review items by rule, because one skill can have hundreds."""
    kept, joined = [f for f in findings if f["severity"] == "block"], {}
    for f in findings:
        if f["severity"] == "block":
            continue
        row = joined.setdefault(f["rule"], dict(f, files=0, count=0))
        row["files"] += 1
        row["count"] += f.get("count", 1)
        if row["files"] > 1:
            row.pop("lines", None)
        row.pop("samples", None)
    return kept + list(joined.values())


def analyze(files):
    rows, digest = manifest(files)
    name, version = metadata(files)
    for path, item in sorted(files.items()):
        filename = PurePosixPath(path)
        if filename.name.casefold() == "skill.md" and path != "SKILL.md":
            raise Refused("Stage only one skill at a time")
        if SENSITIVE_NAME.fullmatch(filename.name) or CREDENTIAL.search(item["text"]):
            raise Refused("Possible credential material. Remove it locally before staging.")
    findings = scan(files)
    return dict(
        name=name,
        version=version,
        digest=digest,
        manifest=rows,
        policy=VERSION,
        findings=findings,
        status=worst(findings),
    )
