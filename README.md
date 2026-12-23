# Skill Guard

**[MIT licensed](LICENSE) · [Forks welcome](CONTRIBUTING.md) · [No support](.github/SUPPORT.md)**

You may fork, modify, and redistribute Skill Guard. This repository does not accept outside contributions, pull requests, feature requests, or support requests.

An agent skill for reviewing other skills before installation. The host handles the conversation and asks a separate restricted reviewer to evaluate intent. A local Python engine freezes the input, checks for risky behavior, keeps the history and publishes only the reviewed snapshot.

**MVP0 · Cooperative hosts · Python 3.9+ on macOS or Linux with renameat2.** The local engine uses only the Python standard library and requires no account or hosted backend. A host model review may use your existing quota and may disclose submitted code to your model provider. The engine never calls a model.

## Try it without installing anything

From the repository root run

```sh
python3 -I -B demo.py
```

The demo runs offline in a temporary directory. It quarantines a fictional Markdown formatter that requests unrelated telemetry, removes that instruction in a fork, shows the diff and stops at independent review. No automatic approval is simulated.

## Use it with an agent

1. Inspect [the skill entry point](skills/skill-guard/SKILL.md), its [reviewer brief](skills/skill-guard/references/security-reviewer.md) and [engine](skills/skill-guard/scripts/guardcore). This bootstrap copy is part of the trusted computing base. Use a source you have verified.
2. Point a compatible agent at the absolute path to `skills/skill-guard/SKILL.md`, or copy just the `skills/skill-guard` directory to its personal skills root. Installing the guard itself is a separate manual decision. No configuration is changed by cloning this repository.
3. Ask the host to use Skill Guard before all add and update requests. If the host cannot restrict an independent reviewer to supplied data only, use audit and repair only. A passing review cannot be inferred from an empty list of findings.

Example request

> Use Skill Guard to inspect the local skill in /path/to/tidy. I only need local Markdown heading cleanup. Show where it reads data, what it sends, and which files conflict with that purpose. Prepare a clean local fork if needed. Do not install anything yet.

For a managed installation, specify the desired profiles and project or user scope before staging. Review-only snapshots have no install targets. Once an independent review passes, confirm that exact digest and those destinations in the host. Shared directories can expose one skill to several agents.

## What the engine does

| Step | Behavior |
| --- | --- |
| Acquire | Read one directory, ZIP subtree, or public GitHub repository subtree at a full commit. Fetching uses HTTPS to codeload.github.com without redirects. Never clone, run setup or extract into discovery roots. |
| Stage | Store exact UTF-8 bytes in private SQLite state. Hash paths, lengths, SHA-256 digests and executable bits. Track declared versions, source and review IDs separately. |
| Check | Screen every included file, including hidden files and bundled dependencies. A hard block prevents release. A reviewer cannot downgrade a block. |
| Review | Give the host a JSON packet. Bind its report to one request ID and digest. Partial, conflicting or adverse results remain held. |
| Repair | Replace or remove individual files in a new candidate with a parent ID, diff and fresh review. The original stays untouched. |
| Publish | Recheck the stored bytes and policy. Install only into new destinations using an exclusive rename per destination. Never overwrite existing installations. |
| Verify | Compare managed files and modes to the recorded manifest. Report timestamp changes separately, including touches that keep the digest intact. |
| Inventory | Record first observation, aliases, unknown installation times and changes between scans. Existing skills do not automatically become trusted. |

The [host protocol](skills/skill-guard/references/operations.md) lists commands, state transitions, supported roots and limits. The [security model](SECURITY.md) explains the enforcement boundary and known limitations.

## Local audit commands

```sh
GUARD="$PWD/skills/skill-guard/scripts/guard.py"
python3 -I -S -B "$GUARD" --help
python3 -I -S -B "$GUARD" inventory --project "$PWD"
python3 -I -S -B "$GUARD" verify
python3 -I -S -B "$GUARD" history
```

These commands write local records under `~/.skill-guard`. Pass `--state /absolute/private/directory` before the command to use a separate registry. The registry directory must be owned by the caller and private. Use the same directory throughout an operation. Keep it out of the repository. The JSON packet and repair diff can contain private source code.

## Testing a fork

```sh
python3 -I -B -m unittest discover -s tests -v
```

Tests use synthetic inputs and temporary homes. Tests that submit predetermined reviewer answers exercise the protocol, never a real model. The demo and tests require no network. Run from the repository root.

## License

Copyright (c) 2026 Harshvardhan Joshi. Skill Guard is released under the [MIT License](LICENSE). The [standalone skill](skills/skill-guard/LICENSE) includes the same notice so it travels with the package.
