import { spawnSync } from "node:child_process";

function inspect(client, command) {
  if (typeof command !== "string" || !/skill|skild|plugin|extension|firecrawl|clawd?hub|ctx7|rulesync|bmad|playbooks|\b(?:axm|pi|agents)\s+(?:install|sync)|agents-dev/i.test(command)) return;
  const result = spawnSync(__PYTHON__, ["-I", "-S", "-B", __CHECK__, client], {
    input: JSON.stringify({ command }), encoding: "utf8", timeout: 4000, windowsHide: true
  });
  try {
    if (result.status === 0) return JSON.parse(result.stdout).reason;
  } catch {}
  return "Skill Guard check unavailable. Stop and inspect the global setup.";
}

function newSkills(client) {
  const result = spawnSync(__PYTHON__, ["-I", "-S", "-B", __CHECK__, client], {
    input: "{}", encoding: "utf8", timeout: 5000, windowsHide: true
  });
  try {
    return JSON.parse(result.stdout).message;
  } catch {}
}
