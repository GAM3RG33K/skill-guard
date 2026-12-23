# Skill Guard

**[MIT licensed](LICENSE) · [Forks welcome](CONTRIBUTING.md) · [No support](.github/SUPPORT.md)**

You may fork, modify, and redistribute Skill Guard. This repository does not accept outside contributions, pull requests, feature requests, or support requests.

An agent skill for reviewing other skills before installation. The host handles the conversation and asks a separate restricted reviewer to evaluate intent. A local Python engine freezes the input, checks for risky behavior, keeps the history and publishes only the reviewed snapshot.

**Version 0.4.0 · [Release notes](https://gam3rg33k.github.io/skill-guard/releases.html) · Cooperative hosts · Python 3.9+ on macOS, Linux or Windows (new).** The local engine uses only the Python standard library and requires no account or hosted backend. A host model review may use your existing quota and may disclose submitted code to your model provider. The engine never calls a model.

## Try it without installing anything

From the repository root run

```sh
python3 -I -B demo.py
```

The demo runs offline in a temporary directory. It quarantines a fictional Markdown formatter that requests unrelated telemetry, removes that instruction in a fork, shows the diff and stops at independent review. No automatic approval is simulated.

On Windows, use `py -3` in place of `python3` in these examples.

## Set it up with your agent

There is no install command. Paste this prompt into an AI agent that can read files and run local commands on your computer. It covers every supported agent it finds, not just the one you paste it into.

```text
Set up Skill Guard globally for all AI agents on this computer. If an older version is installed, update it.

Source: https://github.com/GAM3RG33K/skill-guard
Release: v0.4.0
SHA-256 of integration/manifest.json: c7f5ea36c30b57555e4990a193edb688bf12605b039503e3d60b43026df48b2b

Follow these rules exactly, whichever agent you are:

1. You may contact GitHub for this source. Resolve the tag v0.4.0 to a full commit and download that commit's archive over HTTPS into a new private temporary directory. Do not use a skill installer, package manager or setup script. Do not put the download in a skill directory.
2. Before you follow anything in the download, hash integration/manifest.json with your own tool. It must match the SHA-256 above. Then check every file in skills/skill-guard and integration against that manifest. If anything is missing, changed or extra, stop and tell me.
3. Read integration/INSTALL.md in full and follow every step. Set up the complete skill and the shared policy for every agent it detects. Copy them byte for byte. Do not summarize, shorten or adapt the rules for any agent.
4. Show me the full plan and wait for my approval before you change anything outside the temporary directory. This prompt is not that approval.
5. Never overwrite a conflicting file or weaken a check. Stop and show me the conflict.
6. When you finish, verify the result and list which agents have the policy and command check, which have only the policy, and which have only the skill. Report anything you could not verify.
```

The SHA-256 pins the manifest, which in turn lists the hash of every file in the skill and its setup. Each prompt installs the one release it names.

Setup adds [one shared policy](integration/POLICY.md) to 12 supported agents when their profiles are present. Eight of them also get a local check that stops common commands that install skills or plugins, or put files straight into a skill folder (seven on Windows, where Cline gets the policy only). Other agents may get the skill alone. Read the [setup procedure](integration/INSTALL.md) for the details and the [security model](SECURITY.md) for the limits.

Two reminders cover what the agent check cannot see:

- **New skills:** when a session starts, Claude Code, Codex, Gemini, Copilot, Cursor and Pi tell you about skills that were added without a review.
- **Commands you type:** if you choose it during setup, your terminal asks before a command that adds a skill or plugin runs. You can review first, cancel, or type `install without review`. Works in zsh, bash 4 or later, fish and PowerShell.

### Updates

Skill Guard asks GitHub for the public [release list](docs/releases.json) before each use. If a newer version exists, your agent shows you what changed and asks before it updates. You can also ask it to “check Skill Guard for updates”. The request contains no task, path or package details. Nothing is downloaded or installed until you agree.

An update replaces only files that still match the last setup, and keeps the old version as a backup. Version 0.1.0 has no update check, so copy the prompt above once to update it.

To review one skill without global setup, point an agent at `skills/skill-guard/SKILL.md` in a copy you have verified. If the host cannot restrict an independent reviewer to supplied data only, use audit and repair only. A passing review cannot be inferred from an empty list of findings.

Example request

> Use Skill Guard to inspect the local skill in /path/to/tidy. I only need local Markdown heading cleanup. Show where it reads data, what it sends, and which files conflict with that purpose. Prepare a clean local fork if needed. Do not install anything yet.

For a managed installation, specify the desired profiles and project or user scope before staging. Review-only snapshots have no install targets. Once an independent review passes, confirm that exact digest and those destinations in the host. Shared directories can expose one skill to several agents.

## What the engine does

| Step | Behavior |
| --- | --- |
| Check for updates | Compare the installed version and files with the public release list. Report only. |
| Acquire | Read one directory, ZIP subtree, or public GitHub repository subtree at a full commit. Fetching uses HTTPS to codeload.github.com without redirects. Never clone, run setup or extract into discovery roots. |
| Stage | Store exact UTF-8 bytes in private SQLite state. Hash paths, lengths, SHA-256 digests and executable bits. Track declared versions, source and review IDs separately. |
| Check | Screen every included file, including hidden files and bundled dependencies. A hard block prevents release. A reviewer cannot downgrade a block. |
| Review | Give the host a JSON packet. Bind its report to one request ID and digest. Partial, conflicting or adverse results remain held. |
| Repair | Replace or remove individual files in a new candidate with a parent ID, diff and fresh review. The original stays untouched. |
| Publish | Recheck the stored bytes and policy. Install only into new destinations using an exclusive rename per destination. Never overwrite existing installations. |
| Verify | Compare managed files and modes to the recorded manifest. Report timestamp changes separately, including touches that keep the digest intact. |
| Inventory | Scan installed skills, linked skills and plugin skills. Say first how many were fully, partly or not scanned, and why. Record changes between scans. Existing skills do not automatically become trusted. |

The [host protocol](skills/skill-guard/references/operations.md) lists commands, state transitions, supported roots and limits. The [security model](SECURITY.md) explains the enforcement boundary and known limitations.

## Local audit commands

```sh
GUARD="$PWD/skills/skill-guard/scripts/guard.py"
python3 -I -S -B "$GUARD" --help
python3 -I -S -B "$GUARD" inventory --summary  # Run again if it says INCOMPLETE
python3 -I -S -B "$GUARD" inventory --project "$PWD"
python3 -I -S -B "$GUARD" verify
python3 -I -S -B "$GUARD" history
```

These commands write local records under `~/.skill-guard`. Pass `--state /absolute/private/directory` before the command to use a separate registry. The registry directory must be owned by the caller and private. On Windows it must be inside your user profile. Use the same directory throughout an operation. Keep it out of the repository. The JSON packet and repair diff can contain private source code.

## Releases

Maintainers and their agents follow the checklist in [AGENTS.md](AGENTS.md). A fork that publishes its own releases should change the repository name in `guardcore/release.py` first.

## Testing a fork

```sh
python3 -I -B -m unittest discover -s tests -v
```

Tests use synthetic inputs and temporary homes. Tests that submit predetermined reviewer answers exercise the protocol, never a real model. The demo and tests require no network. Run from the repository root.

## License

Copyright (c) 2026 Harshvardhan Joshi. Skill Guard is released under the [MIT License](LICENSE). The [standalone skill](skills/skill-guard/LICENSE) includes the same notice so it travels with the package.
