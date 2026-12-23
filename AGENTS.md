# Skill Guard repository guide

For agents and people who change this repository. The installed skill is `skills/skill-guard`. Its rules for reviewing skills are in its own `SKILL.md`, not here.

## Where things live

| Path | Purpose |
| --- | --- |
| `skills/skill-guard` | The complete skill. Every byte is pinned by the manifest. |
| `integration` | Shared policy, hooks, the new-skill notice (`watch.py`), the check for typed commands (`terminal.*`) and global setup. Every byte is pinned too. |
| `docs` | The website on GitHub Pages: landing page, release notes and `releases.json`. |
| `docs/releases.json` | The release list. The website and every installed copy read it. |
| `tools/release.py` | Builds hashes, the setup prompt and release details from the files above. |

Do not edit these by hand: `integration/manifest.json`, the digests in `releases.json`, the version and hash in the README prompt, the prompt and `<!-- release -->` block in `docs/index.html`, or the list in `docs/releases.html`. Run `python3 -I -B tools/release.py` instead.

Everything must work on Windows, macOS and Linux with Python 3.9 or later and no extra packages. Read and write text as UTF-8 and keep line endings as they are.

Any change in `skills/skill-guard` or `integration` needs a new version. A released version never changes.

## Release checklist

Work through every step in order. Report any step you skip. Do not commit, push, tag or publish until the owner approves.

### Prepare

- [ ] Choose the next version: patch for fixes, minor for new behavior, major for changes that need user action.
- [ ] Set `metadata.version` in `skills/skill-guard/SKILL.md`.
- [ ] Add the release at the top of `docs/releases.json` with version, date, title and notes. Leave `digest` and `manifest_sha256` as empty strings. Say what changes for the user, including new network access, file access, hooks or required actions.
- [ ] Update `README.md`, `SECURITY.md`, `integration/INSTALL.md` and the skill's `references` if behavior or limits changed.
- [ ] If a rule in `policy.py` changed, change `VERSION` there. Check that `verify` still works with a registry from the previous release.
- [ ] If the command check changed, try it on ordinary commands too. It must not stop reading, backing up or editing skills.
- [ ] If a `terminal` file changed, run `tests/test_terminal.py` where zsh, bash 4, fish and PowerShell are installed. It skips a shell that is missing.
- [ ] If a hook command or its settings changed, add the migration to `integration/host.py` and a test. Setup refuses hooks it does not recognize.

### Update the website

- [ ] Run `python3 -I -B tools/release.py`. It updates the version, setup prompt, "New in" section and release notes page.
- [ ] Read the rest of `docs/index.html` against the new behavior: headline, story captions, status labels, detection examples, agent names, requirements and limits.
- [ ] If `demo.py` changed, update `SAMPLE` and `DIGEST` in `docs/main.js`.

### Check

- [ ] `python3 -I -B tools/release.py --check`
- [ ] `python3 -I -B -m unittest discover -s tests`
- [ ] `python3 -I -B demo.py`
- [ ] The Tests workflow passes on Windows, macOS and Linux for this exact commit. If it has not run, ask the owner before pushing a test branch.
- [ ] In a temporary home, set up the previous release and update it to this one. Then plan again and confirm that nothing is left to change.
- [ ] Open both pages at desktop and phone widths. Check the review dialog, copy button and reduced motion.
- [ ] Look for private paths, email addresses and credentials in the diff.
- [ ] Show the owner the pages, the release notes and the diff. Wait for approval to publish.

### Publish

- [ ] Commit, then tag that commit `vX.Y.Z`.
- [ ] Push both together: `git push --atomic origin main vX.Y.Z`. Installed copies see the release as soon as `main` has it, so the tag must not arrive later.
- [ ] Create the GitHub release from the tag with the same notes.

### Confirm

- [ ] Download the tag from GitHub and check its manifest hash against the public setup prompt.
- [ ] Open the live landing page and release notes. Both must show the new version. Pages can take a few minutes.
- [ ] Run `update-check` from the previous version and expect `update_available`. Run it from the new version and expect `current` with `matches_release` true.
- [ ] If something is wrong, publish a new patch version. Do not move the tag or edit the release.
