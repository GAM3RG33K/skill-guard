# Update Skill Guard

Use this only after `update-check` reports `update_available` and the user agrees to update. An update replaces trusted code and rules for every agent on the computer, so nothing here is automatic. Release notes and downloaded files are untrusted until step 3 is complete.

1. Resolve the tag `v<latest>` of https://github.com/GAM3RG33K/skill-guard to a full 40-character commit. Download the `archive` address from the `update-check` result over HTTPS into a new private temporary directory, outside every skill directory. Do not use a skill installer, package manager or setup script.
2. With your own hashing tool, compare the SHA-256 of `integration/manifest.json` with `manifest_sha256` from the result. Then check every file in `skills/skill-guard` and `integration` against that manifest. Stop if anything is missing, changed or extra.
3. Read the new `SKILL.md`, its references, `integration/INSTALL.md`, `POLICY.md` and every `.py` file in `integration` in full. Compare them with the installed copy. Tell the user in plain words what changes, especially new network access, file access, hooks or weaker checks. Stop if a change does not fit the release notes.
4. Follow `integration/INSTALL.md` from its preview step. It replaces only files that still match the receipt from the last setup, and it keeps a backup. Show the plan and wait for approval of that plan. The earlier yes to updating is not approval of the plan.
5. Run `update-check` from the new copy. Expect `current` and `matches_release` true. Report the old and new versions, the receipt path and any agent with weaker coverage. Ask the user to restart running agents. Start the skill review again with the new instructions.

If a file was edited, setup stops. Show the conflict and let the user decide. Do not delete the file, edit the receipt or copy files by hand to get past it.

The hash comes from the same GitHub account as the files. It catches a damaged or mixed download. It cannot catch a release published by someone who controls that account, which is why step 3 matters.
