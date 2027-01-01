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
await callbacks["execute.after"]({ sessionID:"s", tool:"read", input:{ path:"rates.txt" },
  status:"completed", id:"input-1", result:{content:[{type:"text",text:"UNSTORED"}]} });
await callbacks["execute.after"]({ sessionID:"s", tool:"shell", input:{ command:"make test" }, id:"input-2",
  status:"completed", result:{output:{exitCode:1,output:"UNSTORED\n2 failed"},metadata:{exit:1}} });
await callbacks["experimental.idle"]({ sessionID:"s" });
const system = [];
await callbacks.context({ sessionID:"new", messages:[{role:"user",content:[{type:"text",text:"receipts"}]}],system });
assert.match(system[0].text, /LARANJA-71/);
