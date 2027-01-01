<p align="center">
  <img src="assets/icon.svg" width="128" height="128" alt="">
</p>

<h1 align="center">Bloodmem</h1>

<p align="center">
  <strong>Persistent memory for AI agents, on your machine or in your Cloudflare account.</strong><br>
  Blood · SQLite FTS5 · CLI · MCP over stdio and Streamable HTTP
</p>

<p align="center">
  <a href="https://deploy.workers.cloudflare.com/?url=https://github.com/korefs/bloodmem"><img src="https://deploy.workers.cloudflare.com/button" alt="Deploy to Cloudflare"></a><br>
  <a href="#deploy-to-cloudflare">Generate a token and connect your agent</a>
</p>

<p align="center">
  <a href="https://korefs.github.io/bloodmem/">Website</a> ·
  <a href="#set-up-with-an-agent">Agent setup</a> ·
  <a href="#automatic-memory">Automatic memory</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#your-first-session">First session</a> ·
  <a href="#connect-an-agent-over-mcp">MCP</a> ·
  <a href="#tools">Tools</a> ·
  <a href="#backup-and-restore">Backup</a> ·
  <a href="#development">Development</a>
</p>

Bloodmem stores decisions, discoveries, fixes, and prompts in SQLite. When a session ends, another agent can pick up where you left off, read the session summary, and see how a decision evolved.

For example, save your café menu's caching policy under `cache/menu`. When the policy changes, save the new decision with the same key. Search returns the current decision, and the version history keeps the previous one.

Use Bloodmem from the terminal, connect an MCP client, or embed the [Blood package](core/) in another application. The same Blood code handles search and memory rules everywhere. Search runs alongside the database without a language model or embedding service.

## Set up with an agent

Copy this prompt into a coding agent with terminal access on your machine. It sets up local [automatic memory](#capture-and-recall) for your current client. The prompt is in English and asks the agent to reply in your language.

```text
Set up Bloodmem for me on this machine. Reply in my preferred language throughout, including questions and the final summary. Infer it from our conversation or my app's language, not from this English prompt. If unclear, ask me.

Follow https://github.com/korefs/bloodmem#automatic-memory and the linked installation instructions. Detect my OS and current client (T3 Code, Claude Code, Codex or OpenCode). If the target is unclear or unsupported, ask before making changes.

Check for an existing install first. If needed, clone https://github.com/korefs/bloodmem.git outside my project, install the required CLI dependencies, run make install and ensure bloodmem is on PATH. Skip the ax demo. Ask before privileged changes.

Enable local automatic memory for this client only. Keep existing data and unrelated settings intact. Do not enable remote storage or model extraction. Run bloodmem install --ide NAME --dry-run, replacing NAME with t3code, claude-code, codex or opencode. Check for conflicts before repeating without --dry-run. Ask before replacing any existing integration.

Run bloodmem status and bloodmem doctor. Report what changed, what passed and any remaining steps. Explain how to restart the client, review hook permissions, test recall across two threads in the same project and uninstall the integration.
```

## Automatic memory

After [installing the build dependencies](#installation), run `make install` from this checkout. It installs the native Blood executable in `~/.local/bin`. Add that directory to your PATH. Run the same command to update the binary.

Choose your harness or run `bloodmem install` for a prompt.

| Harness | Install |
|---|---|
| T3 Code | `bloodmem install --ide t3code` |
| Claude Code | `bloodmem install --ide claude-code` |
| Codex | `bloodmem install --ide codex` |
| OpenCode 2.7 | `bloodmem install --ide opencode` |
| All detected harnesses | `bloodmem install --all` |

Restart your harness, review any hook trust prompts, then open a new thread. Try saying **“Remember to use JACARANDA-47 on receipts.”** In a second thread in the same project, ask which code to put on receipts. You can switch harnesses between threads.

The default database is `~/.local/share/bloodmem/memory.db`. Set `BLOODMEM_HOME` to another absolute directory before installing to separate data. All clients using the same database can access every project. Automatic recall filters by the [resolved project name](#projects-and-sessions). Set `BLOODMEM_PROJECT` in the harness environment to distinguish repositories with the same name.

### What gets installed

- **Codex and Claude Code** get a user-level MCP registration and command hooks. The installer backs up existing files on first change as `*.bloodmem.bak`. It respects `CODEX_HOME` and `CLAUDE_CONFIG_DIR`.
- **T3 Code** uses the Codex and Claude Code provider homes on the machine running the T3 server. Open T3 once before installing. Bloodmem reads `$T3CODE_HOME/userdata/settings.json` (default `~/.t3/userdata/settings.json`) and discovers configured instances and existing default homes. It leaves T3 settings untouched. Standalone CLIs sharing those homes share the hooks and their removal.
- **OpenCode v2** loads a generated `plugins/bloodmem.js` adapter from its configuration directory. The adapter registers MCP and forwards events to Blood. The installer leaves JSONC configuration untouched. An existing MCP server named `bloodmem` takes precedence in OpenCode.

```sh
bloodmem install --ide t3code --dry-run
bloodmem status
bloodmem doctor
bloodmem uninstall --ide t3code
```

`status` checks registration files. `doctor` also queries storage. Neither can verify that a running client trusts hooks. Use `bloodmem uninstall --all` to remove managed registrations and hooks from detected homes. Uninstall keeps memory and backups.

### Capture and recall

The [Blood hooks](cli/memory.blood) retrieve up to four project notes on startup or before a prompt. They use search terms from the prompt, with recent observations as a fallback. They automatically record short explicit preferences in English and Portuguese, filenames from supported edit events, and excerpts from final assistant replies. Only events delivered by the host are available. OpenCode uses the session context and idle callbacks. Codex and Claude Code use session, prompt, tool and stop events.

Default extraction runs locally with no model or API key. To let a model select facts, set `BLOODMEM_MODEL_URL` to a Chat Completions endpoint, `BLOODMEM_MODEL` to the model name and optionally `BLOODMEM_MODEL_TOKEN` in the harness environment. HTTPS and loopback HTTP are supported. The model receives up to 24,000 bytes of the final reply. Bloodmem accepts up to three verbatim quotes. Alternatively, `BLOODMEM_EXTRACTOR` takes precedence and names a trusted absolute executable that reads the reply on stdin and writes a short summary on stdout. Empty output skips saving. Extraction runs synchronously and can add latency.

> [!IMPORTANT]
> Review the destination before enabling automatic memory. A remote model or database sends data off the machine and may incur charges. The hooks skip private tags and common credential patterns, but filtering cannot detect every secret. Avoid sensitive projects and protect configuration backups. The installer does not upload existing local memory.

### Automatic memory with a remote Bloodmem

After [deploying the Worker](#deploy-to-cloudflare), make `BLOODMEM_TOKEN` available to both the installer and the harness, including the T3 server if applicable. Use your own URL.

```sh
bloodmem install --ide t3code --remote https://bloodmem.YOUR-SUBDOMAIN.workers.dev/mcp
bloodmem doctor --remote https://bloodmem.YOUR-SUBDOMAIN.workers.dev/mcp
```

The local Blood bridge routes tool calls and hooks to the same remote store. It uses `/usr/bin/curl` for HTTPS with the credential supplied over stdin. Installation checks the endpoint first. A matching pre-existing Codex URL using `bearer_token_env_var = "BLOODMEM_TOKEN"` is reused and left in place on uninstall. Rename conflicting unmanaged registrations before switching stores. To connect just the tools without automatic capture, use the direct HTTP or stdio configuration below.

## Deploy to Cloudflare

Use one remote memory from several machines. The [deploy button](https://deploy.workers.cloudflare.com/?url=https://github.com/korefs/bloodmem) creates a copy of this repo under your Git account and deploys a Worker with a SQLite-backed Durable Object in your Cloudflare account. The compiled Blood module ships with the repo. You can skip the local installation below.

1. Run `openssl rand -hex 32` locally. Keep the 64-character value in your secret manager.
2. Click **Deploy to Cloudflare** above. Set the **secret** `BLOODMEM_TOKEN` to that value, without a `Bearer` prefix. If the setup page skips the prompt, add it under the Worker's **Settings → Variables and Secrets** and deploy the change. The endpoint stays closed until a valid secret is configured.
3. Append `/mcp` to the deployed HTTPS URL. In your MCP client choose **Streamable HTTP** and send `Authorization: Bearer <your token>` on every request. Keep the token out of URLs and Git.

For example, make `BLOODMEM_TOKEN` available in the environment where you run Codex, then register the server with your actual Worker URL.

```sh
codex mcp add bloodmem-cloud \
  --url https://bloodmem.YOUR-SUBDOMAIN.workers.dev/mcp \
  --bearer-token-env-var BLOODMEM_TOKEN
```

Ask the agent to call `mem_stats`, then start a session with an explicit project. A remote Worker cannot see your Git checkout. For `mem_current_project`, an explicit `project` wins over the Worker's `BLOODMEM_PROJECT` setting (initially `default`). Search and export still cover every project when you omit the filter.

> [!IMPORTANT]
> Anyone with the token can read, change, export and delete **all** memory in that deployment. Use separate deployments for separate trust boundaries. Rotating the secret keeps the same database. Each deployment starts empty. To transfer local data use [export and import](#backup-and-restore). Local and remote databases do not sync automatically.

The endpoint accepts a single JSON-RPC message per POST, up to 4 MiB. Use project-scoped exports for larger transfers. Cloudflare manages the SQLite file and [point-in-time recovery](https://developers.cloudflare.com/durable-objects/api/sqlite-storage-api/#pitr-point-in-time-recovery-api). Usage counts toward your account's [Workers](https://developers.cloudflare.com/workers/platform/pricing/) and [Durable Objects](https://developers.cloudflare.com/durable-objects/platform/pricing/) allowances.

## Automatic memory in ax

The [ax integration guide](AX.md) (in Portuguese) explains how the harness uses the same Blood package. When you enable memory, ax retrieves relevant context before each turn and schedules extraction through your configured model provider after the reply. Once you have installed the dependencies in the guide, run `make demo` to test recall across processes with a simulated provider.

## Installation

### Apple Silicon Macs

Use an arm64 terminal with Xcode Command Line Tools and Homebrew. Keep the [ax checkout](https://github.com/korefs/ax) next to this repository to test both projects. Run these commands from the Bloodmem directory. The isolated toolchains do not change your default compiler.

```sh
brew install sqlite utf8proc node@24 python
export PATH="$(brew --prefix node@24)/bin:$(brew --prefix sqlite)/bin:$PATH"
export BLOOD_HOME="$(cd .. && pwd -P)/.blood"
curl -fsSL https://blood-lang.org/install.sh -o "$TMPDIR/install-blood.sh"
for version in 0.0.30 0.0.23; do
  sh "$TMPDIR/install-blood.sh" --root "$BLOOD_HOME" --version "$version" --no-default
done
make test
make demo
```

For later builds, set the same `BLOOD_HOME` and `PATH` in your shell. `make build` builds the CLI with Blood 0.0.30. `make ax` builds the harness with 0.0.23. `make demo` also runs the simulated provider test. Verify both binaries with `file bin/bloodmem ../ax/ax`. Each should report `Mach-O 64-bit executable arm64`. Keep the Homebrew libraries installed. Build on the Mac that will run the binaries because linked libraries can require a newer macOS release.

### Ubuntu

Tested on **Linux x86-64, Ubuntu 24.04** with Blood **0.0.30**, Clang 18, SQLite 3.45.1, and utf8proc 2.9. The [workspace](workspace.blood) pins the compiler version.

From the repository root, install the dependencies and build the CLI.

```sh
sudo apt-get update
sudo apt-get install -y build-essential clang curl git libsqlite3-dev libutf8proc-dev
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.30
export PATH="$HOME/.blood/bin:$PATH"

blood --version
make build
```

The executable is `bin/bloodmem`. It uses the system libraries `libsqlite3` and `libutf8proc` at runtime. Repository detection uses Git. The test suite uses Python 3.

SQLite must support FTS5 with `trigram remove_diacritics 1`, JSON, window functions, and `RETURNING`. If Bloodmem cannot create the index, it fails to open the database. Bloodmem uses native SQLite because the pinned `sql.sqlite` adapter rejected the FTS5 table in the [compatibility test](tests/probe/). See the [Blood setup instructions](https://github.com/anomalyco/blood/tree/v0.0.30#get-started).

## Your first session

Run these blocks in the same terminal. The example creates a temporary database so you can experiment without changing existing data.

```sh
dir=$(mktemp -d)
db="$dir/memory.db"

bin/bloodmem "$db" mem_session_start '{"id":"s1","project":"Shop"}'

bin/bloodmem "$db" mem_save - <<'JSON'
{
  "session_id": "s1",
  "type": "decision",
  "title": "Café menu cache",
  "content": "Cache menu items for 15 minutes to reduce database queries.",
  "topic_key": "cache/menu"
}
JSON

bin/bloodmem "$db" mem_session_end '{"id":"s1","summary":"We set the cache lifetime."}'
```

`mem_save` returns the observation's numeric ID, which is `1` in this new database. Start a second session and look up the decision. Searching for `cafe` without the accent matches “Café”.

```sh
bin/bloodmem "$db" mem_session_start '{"id":"s2","project":"shop"}'
bin/bloodmem "$db" mem_search '{"project":"shop","query":"cafe"}'
```

Update the same topic and inspect the record and its history.

```sh
bin/bloodmem "$db" mem_save - <<'JSON'
{
  "session_id": "s2",
  "type": "decision",
  "title": "Café menu cache",
  "content": "Reduce the cache lifetime to 5 minutes because prices change throughout the day.",
  "topic_key": "cache/menu"
}
JSON

bin/bloodmem "$db" mem_get_observation '{"id":1}'
bin/bloodmem "$db" mem_versions '{"id":1}'
bin/bloodmem "$db" mem_stats '{"project":"shop"}'
```

The observation still has ID `1` and now has `revision_count: 2`. The history shows the original 15-minute policy. The statistics confirm that two sessions produced a single active observation.

```json
{"total_sessions":2,"total_observations":1,"total_prompts":0,"projects":["shop"]}
```

### Use a persistent database

Create a private directory and use the same path for every call that should share memory. Bloodmem creates the database on the first storage operation.

```sh
install -d -m 700 "$HOME/.local/share/bloodmem"
bin/bloodmem "$HOME/.local/share/bloodmem/memory.db" mem_stats
```

The CLI accepts `bloodmem DATABASE TOOL [JSON|-]`. Use a persistent path. Bloodmem rejects `:memory:`. If you omit the JSON argument, the CLI sends `{}`. Pass `-` to read the object from standard input. The CLI writes JSON to stdout and errors to stderr. Errors produce a nonzero exit code. Operations with no return value may print `null`.

## Connect an agent over MCP

For a remote URL, follow [Deploy to Cloudflare](#deploy-to-cloudflare). The steps below use local stdio.

The client starts Bloodmem as a subprocess and communicates over stdin and stdout. If your client uses `mcpServers`, adjust both absolute paths below. The database directory must already exist. To share data with the CLI, point both clients at the same file.

```json
{
  "mcpServers": {
    "bloodmem": {
      "command": "/home/ana/bloodmem/bin/bloodmem",
      "args": ["/home/ana/.local/share/bloodmem/memory.db", "mcp"]
    }
  }
}
```

Once connected, ask the agent to identify the project, start a session with a fresh ID, and search for the topic before recording another decision. With a manual MCP registration, the agent must call tools to save data. Use [automatic memory](#automatic-memory) for capture and recall hooks.

<details>
<summary>Test the protocol without an MCP client</summary>

Using the temporary database from your first session, the final request retrieves the current decision.

```sh
bin/bloodmem "$db" mcp <<'RPC'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"demo","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"mem_search","arguments":{"project":"shop","query":"cafe"}}}
RPC
```

The transport uses JSON-RPC 2.0 with one UTF-8 message per line. The server supports `initialize`, `ping`, `tools/list`, and `tools/call`. Notifications receive no response. For tool calls, check `result.isError` before parsing `result.content[0].text` as JSON. Each input line is limited to 64 MiB.

</details>

## How memory works

### Projects and sessions

- Pass `project` to `mem_current_project` to set the name explicitly. Otherwise Bloodmem checks `BLOODMEM_PROJECT`, then the `project_name` field in `.bloodmem/config.json`, then Git metadata. Outside a repository, it considers a single child repository or the directory name. If several repositories match, it asks you to choose explicitly.
- `mem_session_start` requires `id` and `project`. Use a new string ID for each session. Closed sessions cannot be reopened. Bloodmem normalizes project names to Unicode NFC and lowercase, trims surrounding whitespace, and collapses repeated hyphens or underscores.
- `ownership_mode` defaults to `project_owned`. Observations and prompts inherit the session's project. Use `shared` only when a session needs to accept writes from multiple projects.
- `scope` classifies an observation as `project`, `personal`, or `global`. The default is `project`. The optional `org` field groups observations independently of scope.

> [!IMPORTANT]
> Project detection is advisory. If you omit `project`, search, statistics, and export cover **all projects in the database**. Lookups by ID can also cross project boundaries. Use separate files and operating system permissions to isolate users or clients who should not share data.

### Saving, editing, and version history

Bloodmem processes observation writes in this order.

1. **Operation replay.** If you lose the response to a write, resend the same `operation_id` and arguments. A valid replay returns the original ID without incrementing counters. Use a new key for a new operation.
2. **Topic update.** If an active observation matches the same `topic_key`, project, scope, and `org`, Bloodmem saves the previous version and updates the most recent matching record.
3. **Deduplication.** If no topic matches, Bloodmem looks for a record created in the last 15 minutes with the same project, scope, `org`, type, title, and normalized content. A match increments `duplicate_count`. Content comparisons ignore case and repeated whitespace.
4. **Insertion.** A new observation receives a local `id` and a `sync_id` that can survive export and import.

To correct a passage, call `mem_update` with `find` and `replace`. Replacement is literal and applies to every occurrence. Pass `content` to replace the entire text instead. Metadata-only changes do not create a copy of the text in the version history.

```sh
bin/bloodmem "$db" mem_update '{"id":1,"expected_project":"shop","find":"5 minutes","replace":"3 minutes"}'
bin/bloodmem "$db" mem_timeline '{"observation_id":1,"project":"shop","before":3,"after":3}'
```

To consolidate observations, call `mem_consolidate` with `ids` and `expected_project`. Review the preview, then repeat the request with `confirm: true` and the returned `fingerprint`. Confirmation fails if a source changes in the meantime. Consolidation creates an observation with references to its sources and marks the originals as deleted.

### Search and review

`mem_search` accepts `query` and the filters `project`, `type`, `scope`, and `org`. It returns up to 10 observations by default, with a maximum of 20. A search with no matches may return `null`. Use `mem_recent` to list records without a text query.

| Mode | Behavior |
|---|---|
| Omit `match_mode` | Reserves up to half the results, rounded up, for matches containing every term and fills the remaining slots by relevance. |
| `all` | Requires every term. |
| `any` | Accepts alternative terms. When a query mixes indexable and short terms, it uses only the indexable terms. |

The FTS5 index uses trigrams. Ranking combines BM25 with pinning, recency, revision counts, and duplicate counts. When a term has fewer than three indexable characters and the query requires it, Bloodmem uses a literal `LIKE` comparison. Prompts have their own index and search tool.

An observation's type can set a review date when you first save it. The interval is 3 months for `preference` and `config`, 6 months for `decision`, `discovery`, and `pattern`, and 12 months for `policy`, `architecture`, and `bugfix`. The date flags the record for review. It does not expire or delete the record.

## Tools

All 28 tools below are available through both the CLI and MCP. See `tools/list` or the [Blood tool catalog](core/tools.blood) for required arguments, optional arguments, and accepted types.

| Task | Tools |
|---|---|
| Identify the project and check totals | `mem_current_project`, `mem_stats` |
| Start, inspect, end, and delete sessions | `mem_session_start`, `mem_get_session`, `mem_session_end`, `mem_delete_session` |
| Save, edit, and delete observations | `mem_save`, `mem_update`, `mem_delete` |
| Find observations by text, recency, or ID | `mem_search`, `mem_recent`, `mem_get_observation`, `mem_get_by_sync_id` |
| Inspect versions, surrounding observations, and sources | `mem_versions`, `mem_timeline`, `mem_provenance` |
| Pin, review, and consolidate observations | `mem_pin`, `mem_unpin`, `mem_needs_review`, `mem_review`, `mem_consolidate` |
| Save and retrieve prompts | `mem_save_prompt`, `mem_search_prompts`, `mem_recent_prompts`, `mem_prompt_source`, `mem_delete_prompt` |
| Transfer data | `mem_export`, `mem_import` |

## Privacy and deletion

Local Bloodmem stores text on disk without built-in encryption. The CLI uses `umask 0077` for new files. A connected MCP client can read, modify, and export the database. Connect only trusted clients.

- When saving observations and prompts, Bloodmem replaces complete `<private>…</private>` blocks with `[REDACTED]`. An unclosed tag may leave its contents visible. Remove secrets before submitting data, including summaries, metadata, and backups.
- `mem_save` and `mem_save_prompt` limit the body to 50,000 bytes. They truncate at a UTF-8 character boundary and mark the truncation.
- Editing, pinning, reviewing, consolidating, and deleting observations require `expected_project`. The operation fails if the project does not match the record's owner.
- `mem_delete` hides the observation from search and preserves its versions. With `hard_delete: true`, it also removes the history and keeps a deletion marker. Existing exports still contain the data.
- `mem_delete_prompt` removes the prompt and keeps a record of its identity in a deletion marker. `mem_delete_session` removes a session and its prompts only when no observations remain linked to it, including soft-deleted ones.

## Backup and restore

Use a JSON export to move data between databases. This example uses the temporary directory from your first session and restores the data into a separate file.

```sh
bin/bloodmem "$db" mem_export '{"project":"shop"}' > "$dir/shop.json"
bin/bloodmem "$dir/restored.db" import - < "$dir/shop.json"
bin/bloodmem "$dir/restored.db" mem_stats
```

The CLI accepts the document directly through `import -`. For `mem_import`, pass the document in the `data` field. Import merges records in a transaction. It uses `sync_id` and the update timestamp to prevent older versions from overwriting newer observations. Local numeric IDs can change.

| A JSON export includes | A full database backup also preserves |
|---|---|
| Sessions, observations, pins, soft deletions, prompts, and prompt deletion markers | Version history, the operation log, and local capture evidence |

Bloodmem writes format `0.2.0`. It also reads `0.1.0` and unversioned documents. It rejects backups with nonempty relations. Import only trusted files. To preserve the entire database, use the SQLite backup API or the SQLite CLI's `.backup` command. Copying only the main file during WAL writes can omit transactions.

## Development

The [core package](core/) implements storage, migrations, search, and memory rules in Blood. Local storage calls open a SQLite connection, run a transaction and close the connection. The [stdio server](cli/mcp.blood) and [HTTP server](cloud/http.blood) share the [JSON-RPC dispatcher](core/rpc.blood).

### Cloudflare development

The [build script](scripts/build-cloud) compiles the shared Blood sources with the [Durable Object adapter](cloud/storage.blood) in place of native SQLite FFI. The [Workers bridge](cloud/worker.mjs) maps the WebAssembly imports to HTTP, SQLite, synchronous transactions, Unicode normalization and constant-time comparison. The [Wrangler configuration](wrangler.jsonc) provisions the database.

With Node.js 24 and npm, test the bundled module and check the deployment locally.

```sh
npm ci
npm test
npm run check
```

For manual testing, copy `.dev.vars.example` to `.dev.vars`, set a fresh local token and run `npm run dev`. Connect to `http://127.0.0.1:8787/mcp`. Local development uses its own database.

After changing shared or cloud Blood sources, run `make cloud-test` and include the rebuilt `cloud/bloodmem.wasm` with the source changes. Rebuilding requires Blood 0.0.30, Clang with wasm32 support and `wasm-ld`. Set `BLOOD_CC` and `BLOOD_WASM_LD` if the tools are outside your PATH. On macOS, install `llvm` and `lld` with Homebrew.

### Embed Bloodmem in another Blood program

Add `core` to your workspace members and declare `Dep { name: "bloodmem", allow_ffi: true }` in the consuming package's dependencies. See the [CLI manifest](cli/package.blood). In a function that accepts `path: str` and can propagate errors, provide the native service and call the package.

```blood
provide { bloodmem.Native } {
    let args = std.json.Value.parse(r#"{"project":"shop"}"#)?
    let result = bloodmem.call(path, "mem_stats", args)?
    std.sys.Stdio.write_out("$result\n")?
}
```

`bloodmem.call` takes JSON arguments, returns a JSON string, and reports failures through `bloodmem.Error`. Use `bloodmem.detect` separately for project detection. The host application controls directory and file permissions.

### Testing

On Ubuntu, install the utilities used by the integration tests and [runtime dependency check](tests/runtime.sh).

```sh
sudo apt-get install -y python3 sqlite3 strace
make test
```

| Command | What it runs |
|---|---|
| `make build` | Builds `bin/bloodmem`. |
| `make test` | Builds and checks the code, runs the Blood and integration tests, and verifies runtime dependencies. |
| `make consistency` | Compares CLI and MCP responses and database contents. |
| `make verify` | Runs the test suite, consistency checks, and SQLite probe. |
| `make cloud` | Rebuilds the Worker module from Blood. |
| `make cloud-test` | Rebuilds the module, tests all MCP tools in workerd and runs a Wrangler deployment dry run. |
| `make probe` | Checks migration and FTS5 query support in `sql.sqlite` and `bsqlite`. |

The tests use temporary databases. The [MCP tool audit](AUDITORIA.md) (in Portuguese) lists the tests and limitations for each tool.

### Current scope

Bloodmem provides a CLI, a Blood library, automatic harness integrations, local MCP over stdio and remote MCP on Cloudflare. It does not include a dashboard, automatic database sync or vector search.
