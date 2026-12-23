# Global setup procedure for the host agent

You are the trusted host agent. The user pasted the setup prompt, or agreed to an update found by `update-check`. Follow every step in order. There is no installer command to run or suggest, and no step may be skipped for a particular agent.

These rules are the same for every agent. Copy `POLICY.md` and the skill byte for byte. Never summarize, translate, shorten or adapt them. If a step fails, stop, change nothing further and report the exact message. Never edit the release, the manifest or the checks to make setup pass.

## 1. Confirm the release

Continue only if all of these are true.

- The SHA-256 of `integration/manifest.json` equals the value in the user's prompt, or `manifest_sha256` from `update-check` for an update.
- You resolved the download to a full 40-character commit and the files are in a new private directory outside every skill directory.
- Every file listed under `skill` and `integration` in the manifest exists with the listed SHA-256. `skills/skill-guard` and `integration` contain no other files, apart from `manifest.json` itself. Use your own hashing tool here. Do not run release code to verify the release.

Read `skills/skill-guard/SKILL.md`, all of its `references`, `POLICY.md` and every `.py` file in `integration` in full before you continue. A partial read is not enough.

## 2. Preview

Setup works on Windows, macOS and Linux with a trusted Python 3.9 or later. On Windows, start Python as `py -3` or by its full path. Do not use a Python from a virtual environment or temporary folder, because the hooks keep using the same one.

Run Python in isolated mode (`-I -S -B`) from a trusted working directory. Add the absolute `integration` path to `sys.path`, import `host`, then call `host.plan(home, commit)` and `host.preview(plan)`. `home` is the user's real home directory. Planning is read-only. Print only the preview. The plan object contains private configuration, so never print it or send it to a model.

Leave `clients` unset so that every detected profile is covered. Do not limit setup to the agent you are running in. If the user keeps skills in another home folder, pass its relative path in `extra_roots`.

A refusal means a file differs, is redirected or is already occupied. Show the user which one. Do not delete, overwrite or work around it.

## 3. Ask for approval

Show the user

- the version, commit, skill digest and policy SHA-256
- for an update, `update_from` and what changes between the two versions
- every path that will be created or changed, and every new link
- `command_check`, the agents that get the policy and a check on shell commands
- `policy_only`, the agents that get the policy without a command check
- `skill_only`, the skill folders with no known global instruction file for this setup
- that Claude Code, Codex, Gemini, Copilot, Cursor and Pi also get a check at the start of a session. It lists the names of skill folders, compares them with `~/.skill-guard/seen.json` and tells the user about new ones that Skill Guard did not install. It reads no skill text and contacts nothing.

Explain that existing settings are kept, that backups go to a private folder under `~/.skill-guard`, and that setup changes the global instructions and hooks of the listed agents. Then wait for a clear yes to this plan. The pasted prompt, `-y`, `-g` or an earlier approval does not count.

### Optional: commands that the user types

The checks above cover commands that agents run. If `terminal_available` is not empty and `terminal` is empty, ask one more question. Explain that Skill Guard can also ask the user before a command that they type in a terminal adds a skill, that this adds three marked lines to the start file of each listed shell, or one file for fish, and that it is off unless they want it. Name the shells and files. Also give the reasons in `terminal_left`.

If the user says yes, call `host.plan` again with `terminal=True` and show the new preview. Use the same arguments in every later step. If they say no, change nothing about shells. An update keeps the check where it is already on. If it is off during an update, mention the option in one sentence and do not ask again.

## 4. Apply and verify

In one isolated Python process, call `host.plan` again with the same arguments. Confirm its preview matches what the user approved, then call `host.apply(plan)`. It rechecks the inputs, verifies the result and attempts to restore earlier files if an ordinary error occurs.

Next, in a new process, call `host.plan` and `host.preview` once more. `changes` and `links` must be empty, `create_shared` must be false and `update_from` must be null. This confirms that every skill file is intact in the shared copy, every link points to it, and every policy copy is identical.

Do not test by running a skill installer.

## 5. Report

Give the version, commit, digest, policy SHA-256, receipt path and the three coverage lists. Say plainly that `policy_only` and `skill_only` have weaker coverage. For a `skill_only` agent with a global rules setting, offer to show the user the exact contents of `POLICY.md` to paste there.

Tell the user to restart running agents. Some, including Codex, may ask the user to review or trust a new hook before it runs. The user makes that decision. Do not claim a hook is active until the agent has loaded it. On Windows, also say that Cline has the policy only, and that Codex and Cursor do not document which shell runs their hooks, so those two need a check in the running agent.

If the terminal check was added, tell the user to open a new terminal. Say that it works in interactive zsh, bash 4 or later, fish and PowerShell. It does not work in Command Prompt, the bash 3 that comes with macOS, or a shell where Enter already has another function.

Do not say the computer is protected against all installers. The policy depends on a cooperating agent. The command check recognizes common skill installers and can miss others.

## Updating or removing

An update uses the same steps. `host.plan` finds the newest receipt under `~/.skill-guard` and replaces only what that setup wrote and nobody has changed since. It moves the old skill into the new backup folder and keeps the Python path used by the existing hooks. It refuses an older version, the same version with different files, an edited policy block or an edited file. Show the conflict and let the user decide.

To remove setup, use the newest `receipt.json`. Its `created_files` covers earlier setups too, and `previous_receipt` leads back to the original backups. Preview each change first. Remove only the marked policy block, the marked lines in shell start files, the Skill Guard hook entries and the files listed as created. Keep anything the user changed afterwards.
