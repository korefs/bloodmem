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

The default database is `~/.local/share/bloodmem/memory.db`. Set `BLOODMEM_HOME` to another absolute directory before installing to separate data. All clients using the same database can access every project. Automatic recall filters by the [resolved project name](#projects-and-sessions). Different repositories with the same basename get separate keys. When upgrading, check the [project key](#projects-and-sessions) before expecting older notes in a new thread.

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

The [hooks](cli/memory.blood) call `mem_context` with a limit of six notes and a 4,000-byte budget. Startup and “where did we leave off?” prioritize decisions, approved rules, next steps and the last session. For a specific question the agent may get no extra context. Each excerpt names the observation ID and distinguishes user input, assistant reports and tool evidence. The block is untrusted data.

- Short, explicit preferences in English and Portuguese can revise a subject. Ambiguous changes go to review. A request for history can include up to three earlier versions when the stored scope permits it.
- Supported reads and edits record paths. Patches can include multiple files. For recognized checks such as `pytest` and `make verify`, hooks record reported outcomes, bounded numeric totals and selected diagnostic codes and paths. A count without an exit status leaves the outcome unknown. The hooks omit raw command lines, patches and tool output.
- Explicit checklists and labels like `Next step: validate the refund totals` and `Done: validate the refund totals` can reopen or complete the same task across agents. Matching requires the same normalized description. Hypotheses have a separate section in the summary.
- A final answer can yield up to three observations. Closing the exact session produces a structured summary. Late local worker results, edits and deletions refresh it. OpenCode uses context and idle callbacks. What gets captured depends on events delivered by the client.

Set `BLOODMEM_DISABLED=1` to disable hooks and the observer worker. Manual tools remain available. Full prompt capture is off by default. With `BLOODMEM_CAPTURE_PROMPTS=1`, short eligible prompts (8–1,500 bytes) that are not already explicit preferences can be retained. A configured chat model also receives those prompts to propose rules.

`BLOODMEM_CAPTURE_METRICS=1` also keeps up to three labeled measurements from a successful probe, even if the final reply only says “done”. A line like `Import latency p95: 35.8 ms` supplies the label, value and unit. This requires an explicit zero exit status, short output (up to 4,096 bytes), a recognized unit and a supported launcher (`python`, `python3`, `node`, `bun`, `deno`, `make`, `cargo`, `go`, `npm` or `pnpm`). Repeating the same command in the same directory with the same labels revises the measurement. Labels and values become searchable project notes and can go to the configured remote store or embedding provider. Leave this off for sensitive output.

### Optional models

The default path runs locally without a model or API key. Both model endpoints accept HTTPS or loopback HTTP. Set the environment in the parent of the harness, restart the client and rerun the installer when updating managed registrations.

- **Observation.** Set `BLOODMEM_MODEL_URL` to a Chat Completions endpoint, `BLOODMEM_MODEL` to its model name and optionally `BLOODMEM_MODEL_TOKEN`. The model sees up to 24,000 bytes of the final reply. Proposed quotes and concepts are checked against the source. Local extraction can fill gaps. `BLOODMEM_MODEL_TIMEOUT` defaults to 45 seconds. A trusted absolute executable in `BLOODMEM_EXTRACTOR` takes precedence and receives the reply via stdin. Its stdout is trusted as the summary.
- **Tool evidence.** `BLOODMEM_TOOL_CONTEXT=1` lets the chat model also see up to eight relative paths and check outcomes from the same turn. This requires a matching turn identifier. Bloodmem considers the last 20 session records. A file association from the model must match the supplied paths and becomes a reference, never proof of a modification.
- **Rule selection.** With the chat endpoint configured, `BLOODMEM_RULE_SELECTOR=1` also sends the current question and excerpts from up to 20 eligible approved rules to rank by intent. This adds prompt latency. `BLOODMEM_RULE_TIMEOUT` accepts 1–20 seconds. The default is 20 seconds for a loopback service with an explicit port, allowing a cold CPU model to process the rule list, and 3 seconds for other endpoints. On failure, text or vector matching still works.
- **Background processing.** Model or executable extraction uses a local queue by default for local databases. `BLOODMEM_ASYNC=0` runs synchronously. A remote database defaults to synchronous extraction. Opting in with `BLOODMEM_ASYNC=1` stores pending inputs on this computer under `BLOODMEM_HOME`. Inspect counts with `bloodmem "$db" queue` or drain with `bloodmem "$db" worker` under the original configuration. Session start also tries to resume pending work. A job has up to three attempts. When the chat provider is still unavailable on the final attempt, assistant replies use local extraction. Local publication is atomic. Remote writes are individually idempotent and can be partially visible between retries.

For semantic matching, use an OpenAI-compatible embeddings endpoint or the optional [local CPU service](scripts/embeddings.py). Run the example with Python 3.11+ in a separate terminal.

```sh
python3 -m venv "$HOME/.local/share/bloodmem/venv"
"$HOME/.local/share/bloodmem/venv/bin/python" -m pip install numpy onnxruntime tokenizers==0.22.1
"$HOME/.local/share/bloodmem/venv/bin/python" scripts/embeddings.py --download
```

The service binds to loopback. It shares one model across up to two concurrent inferences so a query can run while a document is being indexed. `--download` fetches pinned, checksum-verified weights and tokenizer from Hugging Face. Further runs can omit that flag. The default `bge-m3` handles multilingual text. For a smaller English model use `--model bge-small-en-v1.5`. Use the same model name in the client.

```sh
export BLOODMEM_EMBEDDING_URL=http://127.0.0.1:8791/v1/embeddings
export BLOODMEM_EMBEDDING_MODEL=bge-m3
db="$HOME/.local/share/bloodmem/memory.db"
bloodmem "$db" mem_current_project
# Optional. Replace shop with the exact project key to index existing notes.
bloodmem "$db" reindex shop
```

The native client can send new eligible project notes, revised text and search questions to that endpoint. Long documents use a batch of up to 32 passages of 2,048 bytes with 160 bytes of overlap. Each document contributes a single score from its best passage. Existing notes require an explicit `reindex`. Repeating the command skips indexed revisions. Time-limited records require explicit indexing and expired records are skipped.

Stored user prompts have a separate index. To embed new prompts and prompt searches, set `BLOODMEM_EMBED_PROMPTS=1`. The independent command `bloodmem "$db" reindex-prompts shop` sends eligible existing prompts in the specified project to the configured endpoint. Run it only if you intend to share that history. Enabling prompt indexing does not turn on prompt capture.

Changing the model replaces that project's old vectors as entries are indexed. Use a distinct model name when weights change. Optional settings include `BLOODMEM_EMBEDDING_TOKEN` and `BLOODMEM_MIN_SIMILARITY` (0–1). An unavailable service leaves text search and saves usable. Strict `mode: "semantic"` needs a valid query vector. The direct Worker accepts vectors from clients. Model calls happen in the native client or bridge.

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

**Upgrade from schema 1.** Make a SQLite backup first. The first open upgrades the schema to 2 in a transaction and rebuilds the text index. Older binaries cannot open the upgraded file. Use the same build for all clients of a database.

Auto-detected names now look like `shop@<24 hex characters>`. The suffix derives from the Git remote host and repository path, or from the common Git directory or local directory when there is no suitable remote. Worktrees sharing an origin resolve to the same project. Credentials are excluded. Existing names stay in the database. Check `mem_stats` and `mem_current_project`. If a legacy key belongs to just this repository, set `BLOODMEM_PROJECT=shop` in its client or add `{"project_name":"shop"}` to its `.bloodmem/config.json`. Avoid a global override across unrelated repositories.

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

To consolidate observations from the same project, scope and organization, call `mem_consolidate` with `ids` and `expected_project`. Review the preview, then repeat the request with `confirm: true` and the returned `fingerprint`. Confirmation fails if a source changes in the meantime. Consolidation creates an observation with references to its sources and marks the originals as deleted.

### Search and review

`mem_search` accepts `query` and the filters `project`, `type`, `scope`, and `org`. It returns up to 10 observations by default, with a maximum of 20. A search with no matches may return `null`. Use `mem_recent` to list records without a text query.

| Mode | Behavior |
|---|---|
| Omit `match_mode` | Reserves up to half the results, rounded up, for matches containing every term and fills the remaining slots by relevance. |
| `all` | Requires every term. |
| `any` | Accepts alternative terms. When a query mixes indexable and short terms, it uses only the indexable terms. |

The FTS5 index uses trigrams. Ranking combines BM25 with pinning, recency, revision counts, and duplicate counts. When a term has fewer than three indexable characters and the query requires it, Bloodmem uses a literal `LIKE` comparison. Prompts have their own index and search tool.

Use a small index to decide what to open. `compact: true` excludes the body. Project-wide timelines interleave observations, prompts and eligible summaries. The default timeline for one observation remains within its session.

```sh
bin/bloodmem "$db" mem_context '{"project":"shop","query":"How long do we cache menus?","budget_bytes":2400}'
bin/bloodmem "$db" mem_search '{"project":"shop","query":"cache","compact":true}'
bin/bloodmem "$db" mem_timeline '{"project":"shop","query":"cache","project_wide":true}'
bin/bloodmem "$db" mem_get_observations '{"project":"shop","ids":[1]}'
bin/bloodmem "$db" mem_search_sessions '{"project":"shop","query":"cache"}'
bin/bloodmem "$db" mem_session_summary '{"project":"shop","session_id":"s1"}'
```

- `mem_search_sessions` finds closed sessions by summary text or by matching eligible observations. It returns one row per session, including a preview and the matching observation ID when available. It keeps mixed sessions out. Use `mem_get_session` for the stored summary or `mem_session_summary` for a summary of live evidence.
- `mem_search_prompts` searches saved questions separately. For a simple word, complete matches come before substrings. With vectors, other words in a partially matching question can support the semantic ranking.
- Filter by `file` (full path or trailing components), `concept`, `session_id` or inclusive `since` and `until`. Use ISO dates or timestamps. Search with an empty query and one of these filters to browse. Timelines also accept a single `prompt_id`, summary `session_id` or ISO `at` anchor.
- Use `mode: "lexical"` to avoid model calls or `mode: "semantic"` for vector-only results. Hybrid retrieval combines reciprocal ranks of BM25 and cosine results. Only vectors matching the model and dimensions participate. Query vectors and compact int8 document vectors are compared in bounded pages. The scan time grows with project size. The explicit `match_mode` options above use text search.
- Optional observation `details` can include `source` (`user`, `assistant`, `tool`, `manual`), `outcome` and arrays such as `facts`, `concepts`, `files_read`, `files_modified`, `files_referenced`, `next_steps` and `procedure`. Use `mem_session_end` with `id`, `project` and `auto_summary: true` for a derived summary.
- Call `mem_rules` with `project` and `state: "pending"`. After human review pass `expected_project`, `id`, `revision_count`, `expected_state` and the new `state` to `mem_rule`. States are `pending`, `approved` and `dismissed`. Suggested `rule` and `tool` records stay out of automatic context until approved. Changes require a fresh review. For an approved rule, explicit `repeat` or `open` events raise its strength and `correction` lowers it. Simply showing a rule has no effect. Set `record_open: true` in `mem_get_observations` when actually opening an approved procedure.

An observation's type can set a review date when you first save it. The interval is 3 months for `preference` and `config`, 6 months for `decision`, `discovery`, and `pattern`, and 12 months for `policy`, `architecture`, and `bugfix`. The date flags the record for review. It does not expire or delete the record.

## Tools

All 35 tools below are available through both the CLI and MCP. See `tools/list` or the [Blood tool catalog](core/tools.blood) for required arguments, optional arguments, and accepted types.

| Task | Tools |
|---|---|
| Identify the project and check totals | `mem_current_project`, `mem_stats` |
| Start, inspect, end, and delete sessions | `mem_session_start`, `mem_get_session`, `mem_session_end`, `mem_delete_session`, `mem_session_summary`, `mem_search_sessions` |
| Save, edit, and delete observations | `mem_save`, `mem_update`, `mem_delete` |
| Find observations by text, recency, or ID | `mem_search`, `mem_recent`, `mem_get_observation`, `mem_get_by_sync_id`, `mem_get_observations` |
| Build context and review rules | `mem_context`, `mem_rules`, `mem_rule` |
| Attach a vector to a specific revision | `mem_embed` |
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
| Sessions, observations with details, rule state and feedback, pins, soft deletions, prompts and their deletion markers | Version history, the operation log, local capture evidence, embeddings and any local queue in this file |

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

The following optional evaluations require Python 3.11+ and use separate temporary stores. The retrieval and continuity scripts download fixed public fixtures. The model tests send test inputs only to endpoints configured for that run.

| Command | What it runs |
|---|---|
| `make eval` | Retrieval, timelines, approved rules and six two-session handoffs with no model. |
| `make eval-vectors` | Retrieval and handoffs with a configured embedding service. |
| `make eval-multilingual` | Portuguese and English paraphrases and unrelated questions. Use the multilingual service above. |
| `make eval-public` | A larger public English retrieval set with 955 documents and 600 questions. |
| `make eval-prompts` | Lexical prompt lookup over ten public conversations, separately and pooled. |
| `make eval-observer` | Configured chat model on synthetic assistant replies, handoffs and prompt-time rule selection. |
| `make clients` | Installed Codex, Claude Code and OpenCode in isolated homes with a loopback test provider. |

The tests use temporary databases. The [MCP tool audit](AUDITORIA.md) (in Portuguese) lists the tests and limitations for each tool.

### Current scope

Bloodmem provides a CLI, a Blood library, automatic harness integrations, local MCP over stdio and remote MCP on Cloudflare. It supports optional hybrid retrieval. A dashboard and automatic database synchronization are outside this release.
