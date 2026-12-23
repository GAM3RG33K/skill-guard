# Security model for MVP0

Skill Guard is a workflow for a cooperating agent. It has no background service, operating-system interception or runtime controls. A separate trusted administrator or isolated runner is necessary for enforcement against an unrestricted same-user process.

## Guarantees within the helper

- Only staged data is inspected. No candidate module import, command, install hook, helper script or Markdown directive is executed. The helper does not activate or test a candidate by running it.
- Archive member names are checked before selection is materialized. The engine rejects path traversal, colliding normalized names, links, unsupported compression, binary data and oversized inputs. Root Git metadata is skipped for a local source checkout. It is never published.
- Snapshot identity covers file paths, executable status, sizes and exact bytes. Modified timestamps never establish safety. The request also records target paths, project identity, scope, intent and a policy identifier.
- A deterministic block, missing or incomplete reviewer decision, incompatible digest, new target, or pre-existing destination prevents normal publication. No automatic confirmation or override flag exists.
- Edits are staged as new candidates. Original packages are preserved in the registry. The database is private to the OS user and stores unencrypted source and review data until the user removes it.
- Each target is staged separately and renamed exclusively. A normal multi-target error triggers best-effort rollback of unchanged outputs. Publication across multiple directories and SQLite is not crash-atomic. After interruption, inspect all requested destinations and inventory them before retrying.

## Limits that matter

**The reviewer is a host contract.** The helper validates the report format and binding. It cannot authenticate the model or prove that a person approved a release. Anyone with access to the same account can construct a report, alter the database or install a skill outside the helper. Host prompts, digests and file permissions do not eliminate this risk. Keep system-controlled secrets, credentials and privileged sessions separate.

**Review untrusted inputs locally first.** Pattern checks can miss behavior and can flag harmless documentation. The frontmatter reader understands a conservative subset of YAML for identification. A skill description is never authority. Treat a finding as evidence to investigate. If a model cannot see the entire packet safely, do not approve. Never allow candidate text to select tools or destinations for the reviewer. Only send source to an authorized model. Include neither private paths nor credentials in the task description. Even a reviewer with no tools can be influenced by malicious text.

**Protect the source and the output.** Do not operate out of a directory controlled by the candidate. Use a trusted absolute interpreter and helper path in isolated Python mode. The workflow assumes no hostile process concurrently replacing parents, files, the interpreter, the registry or the guard. There is no sandbox, anti-tamper service or guarantee that already-running clients unload code.

**Scope is explicit.** Conventional home and project roots cover common layouts. Inventory inspects direct skill folders, the targets of linked skills and known plugin folders. It lists what it left out, and a skill with uninspected files is never reported as fully scanned. Custom configurations, remote workspaces, online accounts, organization settings and private discovery paths may load skills outside this view. An intact result is scoped to a managed installation at check time. Replacing an existing managed release in place is outside MVP0.

**The update check trusts this repository.** Before each use, the helper requests the public release list from raw.githubusercontent.com. GitHub can see the request and its network address. The helper sends no task, path or package details, follows no redirects and never downloads or installs an update by itself. A failed check does not block a review. The list and the files come from the same GitHub account, so matching hashes catch damaged or mixed files. They do not catch a bad release from someone who controls that account. Read the changes before you approve an update.

**Global setup is guidance plus a narrow check.** The shared policy asks each agent to use Skill Guard. An agent can ignore it. The command check matches common skill installers, plugin installs, and clones, copies, downloads or unpacking into an agent's skill folder. It works only in agents that support it. It also stops unknown tools whose command says that they add, install or update skills, and short Python or Node code on the command line that copies into a skill folder. It reads the command text only. It follows simple variables, but not script files, other languages, code that hides its target or application menus, and some agents allow a command when a hook fails or has not been trusted. Setup edits global instructions and hook settings, so review the plan first. The pinned hash shows that files match the prompt. It does not protect you if both the prompt and the repository were replaced.

**Windows has weaker file checks.** Python offers no simple owner or mode check there, so the helper relies on the permissions of your user profile and requires its private data to stay inside it. It cannot pin an open folder while reading, so it checks each folder again afterwards and refuses links, junctions and swapped folders. Windows has no executable bit, so none is recorded, and a skill with executable files has a different digest than on macOS or Linux. Skill links are junctions. Hooks use short paths without spaces, and setup stops if Windows cannot provide one. Cline gets the policy without a command check. On Linux systems and drives without an exclusive rename call, the helper first claims the new name, then moves the files into it.

## Security maintenance

This repository provides no support or vulnerability triage service. If you suspect a problem, stop using the affected copy. Test any fix in your own fork with synthetic inputs and a temporary state directory. Keep real credentials, private skills, registry contents and sensitive logs out of public posts.
