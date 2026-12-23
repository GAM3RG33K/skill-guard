import { spawnSync } from "node:child_process";

function inspect(client, command) {
  if (typeof command !== "string" || !/skill|plugin|extension|firecrawl|clawhub/i.test(command)) return;
  const result = spawnSync(__PYTHON__, ["-I", "-S", "-B", __CHECK__, client], {
    input: JSON.stringify({ command }), encoding: "utf8", timeout: 4000, windowsHide: true
  });
  try {
    if (result.status === 0) return JSON.parse(result.stdout).reason;
  } catch {}
  return "Skill Guard check unavailable. Stop and inspect the global setup.";
}
