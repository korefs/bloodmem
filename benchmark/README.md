# Local MCP search benchmark

This run uses the [Etch benchmark](https://github.com/francogalfre/etch/tree/15f1faf12dd180dd3bb939e6c529f0249e4658f6/benchmark) for its dataset, MCP client, tool adapters and scoring. [compare.py](compare.py) adds Bloodmem and measures search separately from hooks. All timings come from the same run on one machine.

## Results

The table and chart show one configuration per tool. The [raw data](results.json) and [reproduction script](compare.py) retain all seven configurations from the original run.

| Tool | Median | p95 | RAM (PSS) | Tokens per search | Top 5 | First |
|---|---:|---:|---:|---:|---:|---:|
| Bloodmem | 8.33 ms | 13.60 ms | 3.5 MiB | 950 | 32/36 | 23/36 |
| Etch (with model) | 12.96 ms | 20.37 ms | 7.5 MiB | 303 | 32/36 | 26/36 |
| Engram | 19.89 ms | 32.26 ms | 27.2 MiB | 1,071 | 32/36 | 26/36 |
| MCP memory server | 29.15 ms | 59.88 ms | 83.1 MiB | 3,117 | 30/36 | 20/36 |
| Claude-Mem | 61.71 ms | 126.89 ms | 606.9 MiB | 696 | 33/36 | 27/36 |
| Basic Memory | 218.65 ms | 351.84 ms | 628.7 MiB | 1,660 | 32/36 | 20/36 |

[Raw samples and per-question scores](results.json) · [Comparison image](../assets/mcp-search.png)

The run used [Bloodmem dcc95204](https://github.com/korefs/bloodmem/commit/dcc952042fa6c39f6464af56226ea902be481553) built with Blood 0.0.30, [Etch release v0.2.0](https://github.com/francogalfre/etch/releases/tag/v0.2.0) (the Linux binary reports 0.1.1), Engram 3.9.0, `@modelcontextprotocol/server-memory` 2.2.4, Claude-Mem 17.20.9 and Basic Memory 1.1.0. These are the versions tested on 1 January 2027. The host ran Ubuntu 24.04.5 on an AMD EPYC VM with 12 vCPUs, Python 3.12.3, uv 0.14.0, Node 24.22.3, npm 11.19.1 and Bun 1.4.5.

## Method

1. Start a persistent stdio server for each configuration in a separate home and project. Save the same [42 notes](https://github.com/francogalfre/etch/blob/15f1faf12dd180dd3bb939e6c529f0249e4658f6/benchmark/dataset/seed_memories.json) through each tool's MCP interface.
2. Run the [36 questions](https://github.com/francogalfre/etch/blob/15f1faf12dd180dd3bb939e6c529f0249e4658f6/benchmark/dataset/questions.json) once for warm-up and scoring. **Top 5** counts questions where the combined first five results contain all expected keywords, ignoring case. **First** requires all keywords in the first result. This checks keyword coverage. It does not grade an agent's answer. Two questions (q09 and q35) lack at least one expected keyword in the notes.
3. Repeat the questions six times in dataset order. For each question, shuffle the tools with a seeded random generator and query them one at a time. Time the entire adapter search, including stdio, all MCP round trips and result parsing. Exclude startup, saving, warm-up, scoring and token counting. **Median** and **p95** use the 216 elapsed times per configuration. The p95 is the 206th value in ascending order.
4. **Tokens** is the mean number of tokens in the MCP text replies per warm-up question, including intermediate calls, using `o200k_base`. **RAM** is a single Linux proportional set size (PSS) snapshot after the timed searches, summed over each tool's processes. It is not peak usage.

Bloodmem uses `mem_search` with the project, full question and a limit of five, with no embedding provider. The Etch row uses the model distributed with its release. Engram uses `match_mode: "any"`. Claude-Mem searches the index and fetches the matching observations. The MCP memory server uses substring matching, so Etch's adapter searches the full question and individual content words, then ranks by match count. Basic Memory uses `bm_search`. These different calls affect both time and reply size.

This small, warm local workload does not measure large databases, automatic capture, cloud requests or model-generated answers. The VM also ran other processes. See the load and disk activity in the raw results. Transitive packages, model downloads and machine load can change between runs.

## Reproduce on Linux x86-64

Use a disposable environment without other memory servers running. The adapters install third-party code and download models. You need the [Bloodmem build dependencies](../README.md#installation), Python 3.12 at `/usr/bin/python3`, uv, Node, npm, Bun, Git, curl and tar. Run from the Bloodmem repository root.

```bash
set -eu
work=$(mktemp -d)
git archive dcc952042fa6c39f6464af56226ea902be481553 | tar -x -C "$work"
make -C "$work" build
export BLOODMEM_BIN="$work/bin/bloodmem"

git clone https://github.com/francogalfre/etch.git "$work/etch"
git -C "$work/etch" checkout --detach 15f1faf12dd180dd3bb939e6c529f0249e4658f6
export PYTHONPATH="$work/etch/benchmark/harness"
export ETCH_BENCH_ROOT="$work/sandbox-$(basename "$work")"
export ETCH_BIN="$work/release/etch"
export ETCH_MODEL="$work/release/etch-meaning.bin"
mkdir "$work/release"
(
  cd "$work/release"
  for file in SHA256SUMS.txt etch-linux-x86_64.tar.gz etch-meaning.bin; do
    curl -fsSLO "https://github.com/francogalfre/etch/releases/download/v0.2.0/$file"
  done
  sha256sum -c SHA256SUMS.txt --ignore-missing
  tar -xzf etch-linux-x86_64.tar.gz
)
uv run --python /usr/bin/python3 --with tiktoken==0.12.0 benchmark/compare.py > "$work/results.json"
echo "$work/results.json"
```

All tool homes and databases remain under `$work` for inspection. Remove that temporary directory when done.
