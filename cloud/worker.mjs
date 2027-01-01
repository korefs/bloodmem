// Workers host bindings for cloud/*.blood. Each call gets fresh WASM memory.
// The compiled module is shared, with no request, cursor or token state in globals.
import { DurableObject } from "cloudflare:workers";
import module from "./bloodmem.wasm";

const encode = new TextEncoder();
const decode = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });

function runtime(sql) {
  let cursor, pending, response;
  const bindings = [];
  const bytes = (p, n) => new Uint8Array(wasm.memory.buffer, p, n);
  const text = (p, n) => decode.decode(bytes(p, n));
  const stage = value => (pending = encode.encode(value)).length;
  const { exports: wasm } = new WebAssembly.Instance(module, { env: {
    bm_equal(a, n, b, m) {
      return n === m && crypto.subtle.timingSafeEqual(bytes(a, n), bytes(b, m));
    },
    bm_normalize(p, n) { return stage(text(p, n).normalize("NFC")); },
    bm_decompose(p, n) { return stage(text(p, n).normalize("NFD")); },
    bm_read(p, n) { bytes(p, n).set(pending); },
    bm_bind(p, n) { bindings.push(text(p, n)); },
    bm_step(p, n) {
      try {
        if (n) cursor = sql.exec(text(p, n), ...bindings.splice(0)).raw();
        const { value, done } = cursor.next();
        if (done) return -1;
        if (value[0] === null) return -3;
        return stage(String(value[0]));
      } catch (error) {
        return error.message.includes("FOREIGN KEY constraint failed") ? -2 : -3;
      }
    },
    bm_send(status, p, n, hp, hn) {
      response = new Response(n ? bytes(p, n).slice() : null, {
        status,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store",
                   ...JSON.parse(text(hp, hn)) },
      });
    },
  }});
  wasm.__wasm_call_ctors();
  function input(value) {
    const data = typeof value === "string" ? encode.encode(value) : value;
    if (!data.length) return [0, 0];
    const p = wasm.blood_alloc(data.length, 16);
    if (!p) throw new Error("WASM allocation failed");
    bytes(p, data.length).set(data);
    return [p, data.length];
  }
  return { wasm, input, response: () => response };
}

export default {
  fetch(request, env) {
    const { wasm, input, response } = runtime();
    const url = new URL(request.url);
    const meta = JSON.stringify({
      method: request.method, path: url.pathname, server: url.origin,
      origin: request.headers.get("Origin"),
      authorization: request.headers.get("Authorization"),
      version: request.headers.get("MCP-Protocol-Version"),
      type: request.headers.get("Content-Type"),
    });
    if (!wasm.bm_gate(...input(meta), ...input(env.BLOODMEM_TOKEN ?? ""))) {
      return response() ?? new Response(null, { status: 400 });
    }
    return env.MEMORY.getByName("bloodmem").fetch(request);
  },
};

// Count actual bytes even if a client sends a chunked request.
async function readBody(request, limit) {
  if (Number(request.headers.get("Content-Length")) > limit) return null;
  const chunks = [];
  let size = 0;
  if (request.body) {
    for await (const chunk of request.body) {
      size += chunk.length;
      if (size > limit) return null;
      chunks.push(chunk);
    }
  }
  const data = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    data.set(chunk, offset);
    offset += chunk.length;
  }
  return data;
}

export class Memory extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    ctx.storage.transactionSync(() => {
      if (!runtime(ctx.storage.sql).wasm.bm_initialize()) throw new Error("Schema setup failed");
    });
  }

  async fetch(request) {
    const { wasm, input, response } = runtime(this.ctx.storage.sql);
    const body = await readBody(request, wasm.bm_limit());
    if (!body) return new Response(null, { status: 413 });
    // A Blood tool error still carries a JSON-RPC response. Roll back only
    // that transaction and let unexpected host or WASM failures propagate.
    const rollback = Symbol();
    try {
      this.ctx.storage.transactionSync(() => {
        if (!wasm.bm_post(...input(body), ...input(this.env.BLOODMEM_PROJECT ?? ""))) throw rollback;
      });
    } catch (error) {
      if (error !== rollback) throw error;
    }
    return response();
  }
}
