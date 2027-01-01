// Exercise the actual Worker ABI, HTTP transport and Durable Object SQLite in workerd.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomBytes } from "node:crypto";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const token = randomBytes(32).toString("hex");
const config = JSON.parse(readFileSync("wrangler.jsonc", "utf8"));
const url = "https://memory.test/mcp";
const headers = {
  authorization: "Bearer " + token,
  "content-type": "application/json; charset=utf-8",
  accept: "application/json, text/event-stream",
  "mcp-protocol-version": "2025-11-25",
};
function start(secret = token, persist = undefined, wasm = undefined) {
  return new Miniflare(convertV4MiniflareOptions({
    host: "127.0.0.1", cf: false, resourcePersistencePath: persist,
    workers: [{
      name: config.name, compatibilityDate: config.compatibility_date,
      modules: [
        { type: "ESModule", path: config.main },
        { type: "CompiledWasm", path: "cloud/bloodmem.wasm", contents: wasm },
      ],
      durableObjects: Object.fromEntries(config.durable_objects.bindings.map(b =>
        [b.name, { className: b.class_name, useSQLite: config.migrations[0].new_sqlite_classes.includes(b.class_name) }])),
      bindings: { ...config.vars, BLOODMEM_TOKEN: secret },
    }],
  }));
}

function post(server, data, extra = {}) {
  return server.dispatchFetch(url, { method: "POST", headers: { ...headers, ...extra },
    body: typeof data === "string" ? data : JSON.stringify(data) });
}

async function rpc(server, method, params = {}) {
  const res = await post(server, { jsonrpc: "2.0", id: 0, method, params });
  const raw = await res.text();
  assert.equal(res.status, 200, raw.slice(0,500));
  const reply = JSON.parse(raw);
  assert.equal(reply.id, 0);
  assert.equal(reply.jsonrpc, "2.0");
  assert.equal(reply.error, undefined, JSON.stringify(reply.error));
  return reply.result;
}

async function tool(server, name, args = {}, expectError = false) {
  const result = await rpc(server, "tools/call", { name, arguments: args });
  const text = result.content[0].text;
  assert.equal(result.isError, expectError, name + " " + text.slice(0,500));
  return expectError ? text : JSON.parse(text);
}

test("HTTP authentication, origins, protocol version and message framing", async t => {
  const server = start();
  t.after(() => server.dispose());
  const ping = { jsonrpc: "2.0", id: "req", method: "ping" };
  const unauth = await server.dispatchFetch(url, { method: "POST" });
  assert.equal(unauth.status, 401);
  assert.equal(unauth.headers.get("WWW-Authenticate"), 'Bearer realm="bloodmem"');
  assert.equal((await post(server, ping, { authorization: "Bearer " + "1".repeat(64) })).status, 401);
  assert.equal((await post(server, ping, { origin: "https://untrusted.test" })).status, 403);
  assert.equal((await post(server, ping, { origin: "null" })).status, 403);
  assert.equal((await post(server, ping, { "mcp-protocol-version": "other" })).status, 400);
  assert.equal((await post(server, ping, { "content-type": "text/plain" })).status, 415);
  assert.equal((await post(server, ping, { authorization: "bearer " + token })).status, 200);
  const first = await server.dispatchFetch(url, {
    method: "POST", headers: { authorization: headers.authorization, "content-type": "application/json" },
    body: JSON.stringify({ ...ping, method: "initialize", params: { protocolVersion: "2025-11-25" } }),
  });
  assert.equal((await first.json()).result.protocolVersion, "2025-11-25");
  assert.equal((await server.dispatchFetch(url + "/unknown", { headers })).status, 404);
  const get = await server.dispatchFetch(url, { headers });
  assert.equal(get.status, 405);
  assert.equal(get.headers.get("allow"), "POST");
  const init = await rpc(server, "initialize", { protocolVersion: "2025-06-18" });
  assert.equal(init.protocolVersion, "2025-06-18");
  assert.equal(init.serverInfo.name, "bloodmem");
  assert.equal(init.serverInfo.version, /version: "([^"]+)"/.exec(readFileSync("core/package.blood", "utf8"))[1]);
  assert.equal(init.serverInfo._meta["bloodmem/schema"], 2);
  const notice = await post(server, { jsonrpc: "2.0", method: "notifications/initialized" });
  assert.equal(notice.status, 202);
  assert.equal(await notice.text(), "");
  const res = await post(server, ping, { origin: new URL(url).origin });
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.deepEqual(await res.json(), { jsonrpc: "2.0", id: "req", result: {} });
  assert.equal((await post(server, "{")).status, 400);
  assert.equal((await post(server, [ping])).status, 400);
  // Send an unknown-length body. Otherwise workerd can reject Content-Length
  // before the test client finishes writing and the client sees only EPIPE.
  const oversized = new ReadableStream({
    start(controller) {
      for (let i=0; i<64; i++) controller.enqueue(new Uint8Array(65536));
      controller.enqueue(new Uint8Array(1));
      controller.close();
    },
  });
  assert.equal((await server.dispatchFetch(url, {
    method: "POST", headers, body: oversized, duplex: "half",
  })).status, 413);
  const migration = await post(server, { ...ping, method: "tools/call", params: { name: "migrate" } });
  assert.equal((await migration.json()).error.code, -32602);
});

test("missing or malformed secrets fail closed", async () => {
  for (const value of ["", "x".repeat(64)]) {
    const server = start(value);
    try {
      assert.equal((await post(server, {})).status, 503);
    } finally {
      await server.dispose();
    }
  }
});

test("every advertised MCP tool runs against Durable Object SQLite", async t => {
  const server = start();
  t.after(() => server.dispose());
  const { tools } = await rpc(server, "tools/list");
  assert.equal(tools.length, 35);
  const called = new Set();
  const call = (name, args, error) => {
    called.add(name);
    return tool(server, name, args, error);
  };
  const project = "café";
  assert.equal((await call("mem_current_project")).project, "default");
  assert.equal((await call("mem_current_project", { project: " CAFE\u0301 " })).project, project);
  await call("mem_session_start", { id: "s", project, project_provenance: { source: "request_body" } });
  assert.equal((await call("mem_get_session", { id: "s" })).project, project);
  assert.equal((await call("mem_provenance", { entity_kind: "session", entity_id: "s" })).source, "request_body");
  const args = { session_id: "s", title: "São Paulo", content: "Olá <private>secret</private>", type: "decision" };
  const id = await call("mem_save", args);
  const owner = { id, expected_project: project };
  const [hit] = await call("mem_search", { project, query: "sao" });
  assert.equal(hit.id, id);
  assert.equal(hit.content, "Olá [REDACTED]");
  assert.equal((await call("mem_get_by_sync_id", { sync_id: hit.sync_id })).id, id);
  assert.equal((await call("mem_get_observation", { id })).title, args.title);
  await call("mem_update", { ...owner, find: "Olá", replace: "Almoço" });
  assert.equal((await call("mem_versions", { id }))[0].content, hit.content);
  assert.equal(await call("mem_search", { query: "ola" }), null);
  assert.equal((await call("mem_search", { query: "almoco" }))[0].id, id);
  await call("mem_pin", owner);
  assert.equal((await call("mem_export")).observations[0].pinned, true);
  await call("mem_unpin", owner);
  await call("mem_review", owner);
  assert.equal(await call("mem_needs_review"), null);
  assert.equal((await call("mem_timeline", { observation_id: id })).focus.id, id);
  assert.equal((await call("mem_recent"))[0].id, id);
  const pid = await call("mem_save_prompt", { session_id: "s", content: "Açúcar 🌎", source_inbox_id: "i" });
  const [prompt] = await call("mem_search_prompts", { query: "acucar" });
  assert.equal(prompt.id, pid);
  const promptVector = { embedding_model:"prompt-model", embedding:[0,1] };
  await call("mem_embed", { ...promptVector, entity_kind:"prompt", id:pid, revision_count:1, expected_project:project });
  const question = { ...promptVector, project, query:"sweetener", mode:"semantic" };
  assert.equal((await call("mem_search_prompts", question))[0].id, pid);
  assert.equal((await call("mem_recent_prompts"))[0].id, pid);
  const source = { sync_id: prompt.sync_id };
  assert.equal((await call("mem_prompt_source", source)).Kind, "live");
  await call("mem_delete_prompt", { id: pid });
  assert.equal(await call("mem_search_prompts", question), null);
  assert.equal((await call("mem_prompt_source", source)).Kind, "deleted");
  const other = await call("mem_save", { ...args, title: "Second", type: "rule",
    content: "Run the suite before merging", details: { files_modified: ["src/test.ts"], concepts: ["testing", "validação"] } });
  const [pending] = await call("mem_rules", { project, state: "pending" });
  assert.equal(pending.id, other);
  assert.deepEqual((await call("mem_context", { project })).ids, [id]);
  const review = { id: other, expected_project: project, revision_count: 1 };
  await call("mem_rule", { ...review, state: "approved" });
  await call("mem_rule", { ...review, state: "approved", event: "repeat" });
  assert.ok((await call("mem_rules", { project, state: "approved" }))[0].strength > 1.5);
  assert.equal((await call("mem_context", { project, limit: 1 })).ids.length, 1);
  const accent = await call("mem_context", { project, query: "validacao" });
  assert.deepEqual(accent.ids, [other]);
  assert.match(accent.context, /validação/);
  const vector = { embedding: [0.1, 0.8, -0.5], embedding_model: "test" };
  await call("mem_embed", { ...review, ...vector, embedding_parts: [[-1, 0, 0],[-0.9,0,0]] });
  const hits = await call("mem_search", { ...vector, mode: "semantic", project, query: "checks",
    file: "test.ts", concept: "testing", compact: true });
  assert.equal(hits[0].id, other);
  assert.ok(hits[0].similarity > 0.99);
  assert.ok(!("content" in hits[0]));
  const second = await call("mem_search",{ ...vector, embedding:[-1,0,0], mode:"semantic",project,query:"other part" });
  assert.deepEqual(second.map(x=>x.id), [other]);
  assert.equal(second[0].passage,1);
  const ctx = await call("mem_context", { ...vector, project, query: "checks", budget_bytes: 256 });
  assert.deepEqual(ctx.ids, [other]);
  assert.equal(new TextEncoder().encode(ctx.context).length, ctx.bytes);
  assert.ok(ctx.bytes <= 256);
  assert.deepEqual((await call("mem_get_observations", { project, ids: [other, id], record_open: true })).map(x => x.id), [other, id]);
  assert.equal((await call("mem_timeline", { project, project_wide: true, query: "suite" })).focus.id, other);
  assert.ok((await call("mem_session_summary", { project, session_id: "s" })).observation_ids.includes(other));
  const plan = { ids: [id, other], expected_project: project };
  const { fingerprint } = await call("mem_consolidate", plan);
  const merged = await call("mem_consolidate", { ...plan, confirm: true, fingerprint });
  assert.equal((await call("mem_stats")).total_observations, 1);
  await call("mem_session_end", { id: "s", summary: "done" });
  assert.equal((await call("mem_search_sessions", { project, query:"done" }))[0].id, "s");
  const data = await call("mem_export", { project });
  assert.equal(data.observations.length, 3);
  assert.equal(data.sessions[0].summary, "done");
  await call("mem_delete", { id: merged.id, expected_project: project });
  assert.equal((await call("mem_stats")).total_observations, 0);
  await call("mem_session_start", { id: "empty", project });
  await call("mem_delete_session", { id: "empty" });
  const restored = start();
  t.after(() => restored.dispose());
  assert.equal((await tool(restored, "mem_import", { data })).observations_imported, 3);
  assert.equal((await tool(restored, "mem_search", { query: "almoco" }))[0].sync_id, merged.sync_id);
  assert.equal((await call("mem_import", { data })).sessions_imported, 0);
  assert.deepEqual([...called].sort(), tools.map(x => x.name).sort());
});

// CI can provide the pre-upgrade artifact without shipping a second Worker.
if (process.env.BLOODMEM_V1_WASM) {
  test("upgrade a live v1 Durable Object and reindex both virtual tables", async () => {
    const dir = mkdtempSync(join(tmpdir(), "bloodmem-upgrade-"));
    let server = start(token, dir, readFileSync(process.env.BLOODMEM_V1_WASM));
    try {
      assert.equal((await rpc(server, "tools/list")).tools.length, 28);
      const session = { id: "v1", project: "legacy" };
      await tool(server, "mem_session_start", session);
      const data = { session_id: session.id, content: "Remember the old route" };
      const id = await tool(server, "mem_save", { ...data, title: "Café", type: "decision" });
      await tool(server, "mem_save_prompt", data);
      const backup = await tool(server, "mem_export", {});
      assert.equal(backup.observations[0].content, data.content);
      assert.equal(backup.prompts[0].content, data.content);
      await server.dispose();
      server = start(token, dir);
      assert.equal((await tool(server, "mem_search", { query: "cafe" }))[0].id, id);
      assert.equal((await tool(server, "mem_search_prompts", { query: "route" }))[0].content, data.content);
      await tool(server, "mem_session_end", { ...session, auto_summary: true });
      const result = await tool(server, "mem_get_session", { id: session.id });
      assert.deepEqual(JSON.parse(result.summary).decisions, [data.content]);
    } finally {
      await server.dispose();
      rmSync(dir, { recursive: true, force: true });
    }
  });
}

if (process.env.BLOODMEM_PREVIOUS_WASM) {
  test("compatible Worker rollback keeps data written after the upgrade", async () => {
    const dir = mkdtempSync(join(tmpdir(), "bloodmem-rollback-"));
    const previous = readFileSync(process.env.BLOODMEM_PREVIOUS_WASM);
    let server = start(token, dir, previous);
    try {
      await tool(server, "mem_session_start", { id: "before", project: "legacy" });
      await server.dispose();
      server = start(token, dir);
      const id = await tool(server, "mem_save", {
        session_id: "before", title: "Later", content: "written after upgrade"
      });
      await server.dispose();
      server = start(token, dir, previous);
      assert.equal((await tool(server, "mem_get_observation", { id })).content, "written after upgrade");
    } finally {
      await server.dispose();
      rmSync(dir, { recursive: true, force: true });
    }
  });
}

test("transactions roll back after partial imports, validation and SQL failures", async t => {
  const server = start();
  t.after(() => server.dispose());
  const data = { sessions: [{ id: "ghost", project: "demo" }, { id: "" }] };
  assert.match(await tool(server, "mem_import", { data }, true), /session id/);
  assert.equal((await tool(server, "mem_stats")).total_sessions, 0);
  const orphan = { session_id: "ghost", project: "demo", title: "x", content: "y" };
  assert.match(await tool(server, "mem_save", orphan, true), /FOREIGN KEY/);
  assert.equal((await tool(server, "mem_stats")).total_observations, 0);
  await tool(server, "mem_session_start", { id: "ghost", project: "demo" });
  await tool(server, "mem_save", orphan);
  await tool(server, "mem_delete", { id: 1, expected_project: "wrong" }, true);
  assert.equal((await tool(server, "mem_get_observation", { id: 1 })).content, "y");
});

test("concurrent writes replay once and survive a fresh runtime", async () => {
  const dir = mkdtempSync(join(tmpdir(), "bloodmem-do-"));
  let server = start(token, dir);
  try {
    await tool(server, "mem_session_start", { id: "s", project: "x" });
    const args = { session_id: "s", title: "Replay", content: "🚀".repeat(12000), operation_id: "same" };
    const ids = await Promise.all(Array.from({ length: 8 }, () => tool(server, "mem_save", args)));
    assert.deepEqual(ids, Array(8).fill(1));
    await server.dispose();
    server = start(token, dir);
    const row = await tool(server, "mem_get_observation", { id: 1 });
    assert.equal(row.duplicate_count, 1);
    assert.equal(row.content, args.content);
    assert.equal((await tool(server, "mem_search", { query: "Replay" }))[0].id, 1);
  } finally {
    await server.dispose();
    rmSync(dir, { recursive: true, force: true });
  }
});
