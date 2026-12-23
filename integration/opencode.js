function guard(event) {
  const reason = inspect("opencode", event.command);
  if (reason) {
    event.command = "printf '%s\\n' 'Direct installer stopped. Ask to use Skill Guard instead.' >&2 && exit 2";
    throw new Error(reason);
  }
}

export default {
  id: "skill-guard",
  async setup(ctx) {
    await ctx.shell.hook("create.before", guard);
    await ctx.tool.hook("execute.before", (event) => {
      if (["bash", "shell"].includes(event.tool)) guard(event.input);
    });
  },
  async server() {
    return {
      "tool.execute.before": async (event, output) => {
        if (["bash", "shell"].includes(event.tool)) guard(output.args);
      }
    };
  }
};
