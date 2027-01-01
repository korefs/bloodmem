// Drive the installed OpenCode v2 adapter against the real Blood binary.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
const plugin = (await import(pathToFileURL(process.argv[2]))).default;
const callbacks = {};
const hook = async (name, callback) => { callbacks[name] = callback; };
let server;
await plugin.setup({
  location: { directory: process.cwd() },
  mcp: { transform: async fn => fn({ get() {}, set(key, value) { server = value; } }) },
  tool: { hook },
  session: { hook, context: async () => [
    {type:"assistant",content:[{type:"text",text:"Fixed billing by using LARANJA-71 for receipts."}]}
  ] },
});
assert.equal(server.command[1], "bridge");
await callbacks["execute.after"]({ sessionID:"s", tool:"edit", input:{ filePath:"billing.blood" }, status:"completed" });
await callbacks["experimental.idle"]({ sessionID:"s" });
const system = [];
await callbacks.context({ sessionID:"new", messages:[{role:"user",content:[{type:"text",text:"receipts"}]}],system });
assert.match(system[0].text, /LARANJA-71/);
