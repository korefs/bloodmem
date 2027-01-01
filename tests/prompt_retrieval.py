"""Evaluate the separate prompt index against the Claude-Mem LOCOMO prompt sample."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import statistics
import subprocess
import tempfile

from public_retrieval import BIN, ROOT, locomo, read, reference_run, scores


def sample(folder):
    docs, questions = locomo(folder)
    name = "prompt-search-eval.ts"
    # Read just the pinned stop-word data. Do not execute downloaded source.
    source = read(folder.parent / name if folder else None, f"{ROOT}/{name}").decode()
    declaration = source.split("const STOPWORDS = ", 1)[1].split(".split(", 1)[0]
    stop = set(" ".join(re.findall("'([^']*)'", declaration)).split())

    def words(text):
        tokens = [w.removesuffix("'s").replace("'", "") for w in re.findall("[a-z0-9']+", text.lower())]
        return [w for w in tokens if len(w) >= 3 and w not in stop]

    # Reproduce the JS linear congruential generator, including rounding at
    # double precision. Only the sampled prompts determine the known-item IDs.
    state = 42.0

    def draw(n):
        nonlocal state
        state = (state * 1103515245 + 12345) % (2**31)
        return state / (2**31) * n

    queries = []
    for project in sorted({d[1] for d in docs}):
        rows = [(key, Counter(words(content))) for key, p, _, content, _ in docs if p == project]
        df = Counter(word for _, counts in rows for word in counts)
        for _, p, text, truth in questions:
            if p != project:
                continue
            terms = sorted(set(words(text)) & df.keys(), key=lambda w: (df[w], w))
            if len(terms) >= 2:
                queries.append((project, "question", " ".join(terms[:2]), truth))
        candidates = [row for row in rows if len(row[1]) >= 6]
        for _ in range(100):
            key, counts = candidates.pop(int(draw(len(candidates))))
            chosen = []
            for group in ("single", "double"):
                weights = {w: tf * math.log(len(rows) / df[w]) for w, tf in counts.items() if w not in chosen}
                target = draw(sum(weights.values()))
                for word, weight in weights.items():
                    target -= weight
                    if target <= 0:
                        break
                chosen.append(word)
                queries.append((project, group, " ".join(chosen), {key}))
    return docs, queries


def fingerprint(queries):
    lines = ["\t".join((p, group, query, *sorted(truth))) for p, group, query, truth in queries]
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def run(home, args):
    docs, queries = sample(args.fixtures)
    ref = reference_run()["prompts"]
    if len(queries) != 3507 or fingerprint(queries) != ref["sample"]:
        raise AssertionError("Mismatched prompt evaluation sample")
    db = home / "prompts.db"
    env = dict(PATH=os.environ["PATH"], HOME=str(home))
    if args.vectors:
        env.update({k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_EMBEDDING_")})
        if not env.get("BLOODMEM_EMBEDDING_URL"):
            raise SystemExit("--vectors requires a configured embedding endpoint")
        env["BLOODMEM_EMBED_PROMPTS"] = "1"

    def call(tool, **kw):
        output = subprocess.run([BIN, db, tool, "-"], text=True, capture_output=True, env=env,
                                input=json.dumps(kw), timeout=120, check=True)
        return json.loads(output.stdout)

    def project(p):
        return "all" if args.pooled else p

    sessions = sorted({project(d[1]) for d in docs})
    prompts = [dict(sync_id=k,session_id=project(p),project=project(p),content=text,created_at=date)
               for k,p,_,text,date in docs]
    result = call("mem_import", data=dict(sessions=[dict(id=p,project=p) for p in sessions], prompts=prompts))
    if result["prompts_imported"] != len(docs):
        raise AssertionError("Incomplete import")
    if args.vectors:
        for p in sessions:
            output = subprocess.run([BIN, db, "reindex-prompts", p], text=True, capture_output=True, env=env,
                                    timeout=5400, check=True)
            print(p, output.stdout.strip(), flush=True)
    stats = defaultdict(list)
    vector_hits = 0
    with subprocess.Popen([BIN, db, "mcp"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env=env) as client:
        for i, (p, group, text, truth) in enumerate(queries):
            params = dict(name="mem_search_prompts", arguments=dict(project=project(p), query=text, limit=10))
            print(json.dumps(dict(jsonrpc="2.0",method="tools/call",id=i,params=params)),file=client.stdin,flush=True)
            if not select.select([client.stdout], [], [], 30)[0]:
                client.kill()
                raise TimeoutError("Prompt search timed out")
            response = json.loads(client.stdout.readline())
            if response["id"]!=i or response["result"]["isError"]:
                raise AssertionError(response)
            found = json.loads(response["result"]["content"][0]["text"]) or []
            if any(o["project"]!=project(p) for o in found):
                raise AssertionError("Cross-project prompt")
            vector_hits += any("similarity" in o for o in found)
            keys = [o["sync_id"] for o in found]
            stats[group].append((len(set(keys[:1]) & truth)/len(truth), *scores(keys, truth)))
    if args.vectors and not vector_hits:
        raise AssertionError("No semantic prompt matches")
    mode = "pooled" if args.pooled else "quality"
    policy = "hybrid" if args.vectors else "lexical"
    print(mode, policy, len(queries), "queries with", vector_hits, "using vectors")
    failures = []
    if args.check and args.vectors and vector_hits != len(queries):
        failures.append(f"vector hits missing for {len(queries)-vector_hits} queries")
    for group, values in stats.items():
        for metric, column in zip(("recall1", "ndcg10", "recall10", "mrr10"), zip(*values), strict=True):
            score = statistics.mean(column)
            expected = ref[mode][policy][group][metric]
            print(group, len(values), metric, f"{score:.4f}", "reference", expected)
            if args.check and round(score, 3) < expected:
                failures.append(f"{group} {metric}")
    if failures:
        raise SystemExit("Below reference for " + ", ".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, help="Local scripts/eval/.cache directory of the reference")
    parser.add_argument("--vectors", action="store_true", help="Send public prompts and queries to the configured endpoint")
    parser.add_argument("--pooled", action="store_true", help="Put the ten conversations in a single project")
    parser.add_argument("--check", action="store_true", help="Compare to the recorded results at their published precision")
    with tempfile.TemporaryDirectory() as root:
        run(Path(root), parser.parse_args())
