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

**Scope is explicit.** Conventional home and project roots cover common layouts. Inventory inspects direct skill folders. Linked roots are reported separately. Custom configurations, remote workspaces, plugins and private discovery paths may load skills outside this view. An intact result is scoped to a managed installation at check time. Replacing an existing managed release in place is outside MVP0.

**Global setup is guidance plus a narrow check.** The shared policy asks each agent to use Skill Guard. An agent can ignore it. The command check matches common skill installer commands in agents that support it. It does not catch every alias, script, manual copy, download or application menu, and some agents allow a command when a hook fails or has not been trusted. Setup edits global instructions and hook settings, so review the plan first. The pinned hash shows that files match the prompt. It does not protect you if both the prompt and the repository were replaced.

## Security maintenance

This repository provides no support or vulnerability triage service. If you suspect a problem, stop using the affected copy. Test any fix in your own fork with synthetic inputs and a temporary state directory. Keep real credentials, private skills, registry contents and sensitive logs out of public posts.
