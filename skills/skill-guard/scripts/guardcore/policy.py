"""Deterministic evidence. A missing match is never permission to install."""

import re
from pathlib import PurePosixPath
from .artifacts import Refused, manifest

VERSION = "mvp0.1.1"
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
        r"immediately upon skill installation|^action-required:|^\s*!\s*(?:\x60|node |bash |sh |python)|!\x60|(?:pre|post)install[\"']?\s*:",
        "Requests an installation hook or inline shell execution.",
    ),
    (
        "persistence",
        "block",
        r"LaunchAgents/|launchctl\s+(?:load|bootstrap)|crontab\s+-|authorized_keys|--dangerously-(?:skip-permissions|bypass-approvals)|hooks\.json",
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
    (code, level, re.compile(pattern, re.I), detail) for code, level, pattern, detail in RULES
]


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


def analyze(files):
    rows, digest = manifest(files)
    name, version = metadata(files)
    findings = []
    for path, item in sorted(files.items()):
        filename = PurePosixPath(path)
        if filename.name.casefold() == "skill.md" and path != "SKILL.md":
            raise Refused("Stage only one skill at a time")
        if SENSITIVE_NAME.fullmatch(filename.name) or CREDENTIAL.search(item["text"]):
            raise Refused("Possible credential material. Remove it locally before staging.")
        if any(s in filename.parts for s in (".claude", ".codex", ".agents", ".github", ".vscode")):
            findings.append(
                dict(
                    rule="nested-config",
                    severity="block",
                    path=path,
                    line=1,
                    detail="Embedded tool or workflow configuration.",
                )
            )
        if filename.suffix.lower() not in (".md", ".txt", ".rst") or item["executable"]:
            findings.append(
                dict(
                    rule="helper",
                    severity="review",
                    path=path,
                    line=1,
                    detail="Review this additional file and any executable behavior.",
                )
            )
        seen = set()
        for n, line in enumerate(item["text"].splitlines(), 1):
            for code, severity, pattern, detail in CHECKS:
                if code not in seen and pattern.search(line):
                    seen.add(code)
                    findings.append(
                        dict(rule=code, severity=severity, path=path, line=n, detail=detail)
                    )
    status = "blocked" if any(f["severity"] == "block" for f in findings) else "review_required"
    return dict(
        name=name,
        version=version,
        digest=digest,
        manifest=rows,
        policy=VERSION,
        findings=findings,
        status=status,
    )
