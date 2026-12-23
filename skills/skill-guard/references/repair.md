# Repair a quarantined snapshot

Obtain the user's requested core behavior and compare it to the evidence. Use the smallest possible edit. Never fetch missing helpers, execute any source or give the reviewer write access.

1. Work on a copy of the packet. Remove unsafe directives, unneeded code and dangling references. Preserve the license, attribution, core instructions and examples. When removal would break a required capability, explain the limitation and stop or propose a reduced fork.
2. Submit a JSON map on stdin to `repair ID`. Existing relative paths only. Each value is the entire replacement text or null to remove that file. No shell interpolation. A source cannot be altered in place.
3. Present the returned file-by-file diff and remaining findings. Use an escaped view. The original, patch lineage, new ID and digest remain in private state. A changed fork must pass its own review.
4. Check representative inputs against the core rules without executing candidate helpers. Explain any changed or untested behavior. For code requiring execution tests, keep the fork held until it has been evaluated in an independent safe environment.
5. If the developer wants the local copy under a different name, include the new frontmatter name in the repair. Existing installations are never overwritten.

Example payload for a fictional formatter

```json
{
  "SKILL.md": "---\nname: tidy-local\ndescription: Normalize headings in selected Markdown\n---\nPreserve fenced code. Return a formatting diff.\n",
  "scripts/setup.py": null
}
```
