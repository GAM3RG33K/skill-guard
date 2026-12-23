export default function skillGuard(pi) {
  pi.on("tool_call", (event) => {
    if (event.toolName !== "bash") return;
    const reason = inspect("pi", event.input.command);
    if (reason) return { block: true, reason };
  });
  pi.on("session_start", (_event, ctx) => {
    const message = newSkills("pi-start");
    if (message) ctx.ui.notify(message, "warning");
  });
  pi.on("user_bash", (event) => {
    const output = inspect("pi", event.command);
    if (output) return { result: { output, exitCode: 2, cancelled: false, truncated: false } };
  });
}
