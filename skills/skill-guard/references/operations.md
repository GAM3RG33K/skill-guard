# Operations

Use the trusted helper from SKILL.md. All state is local. Commands have one JSON result on stdout. A nonzero status requires attention.

| Request | Command |
| --- | --- |
| Compare this copy with the public release list | `update-check` |
| Check conventional user roots | `inventory` |
| Check conventional project roots | `inventory --project /absolute/project` |
| Include a custom directory containing skill folders | `inventory --root /custom/skills` |
| Audit a folder without granting an installation target | `stage /path/to/skill --intent "Format headings locally"` |
| Review one ZIP subtree for two project profiles | `stage /path/source.zip --subdir repo/skills/tidy --intent "Format headings locally" --project /absolute/project --agent claude --agent codex` |
| Stage a pinned repository folder | `stage gh:owner/repo@FULL_COMMIT --subdir skills/tidy --intent "Format headings locally" --global --agent opencode` |
| Obtain the review packet | `packet ID` |
| Submit reviewer JSON on stdin | `review ID` |
| Submit replacement JSON on stdin | `repair ID` |
| Publish after human confirmation | `publish ID --digest FULL_SHA256` |
| Check all managed copies for drift | `verify` |
| Read local events | `history [--id ID]` |

One stage call handles one skill. GitHub sources require a lowercase 40-character commit ID. Only the requested archive subtree enters the snapshot. Local directories must be exact. Reject links, ambiguous paths, credential matches, binary files and invalid UTF-8. Limits are 16 MiB compressed, 4 MiB per selected skill, 1 MiB per file, and 512 files. An audit-only candidate has no publishable target. Restage it to select targets and request a new review.

| Client | Global relative to home | Project relative to root |
| --- | --- | --- |
| shared | .agents/skills | .agents/skills |
| codex | .codex/skills | .agents/skills |
| claude | .claude/skills | .claude/skills |
| opencode | .config/opencode/skills | .opencode/skills |
| gemini | .gemini/skills | .gemini/skills |
| copilot | .copilot/skills | .github/skills |
| cursor | .cursor/skills | .cursor/skills |

These are conventional locations, independent of which clients are installed. Confirm paths with the user when their configuration differs. Shared roots can reach additional clients. Identical destination paths are written once.

Inventory is observational and checks immediate child folders. An audit-only receipt has scope `audit` and no write targets. A blocked `packet` exits 2 with JSON for inspection and repair only. Review submissions for blocked candidates are refused. Reviewer packets omit local provenance and destination paths. Files and the task text can still contain sensitive information.

Existing skills are unmanaged unless installed through this registry. First seen is distinct from installed at. Aliases report their resolved location without scanning arbitrary targets. Review each trusted physical source separately. Changes to unmanaged items set changed_since_last_seen when a prior digest or resolved location is available. A missing or changed managed copy is a verification failure. A timestamp-only change is recorded separately and retains intact status. Do not reinstall automatically.

State includes complete candidate content, source paths, requests, review summaries and history. Keep the directory private, outside projects and cloud-synced folders. Access to this state is equivalent to access to the submitted code. Checksums identify changes and cannot prevent same-user tampering.
