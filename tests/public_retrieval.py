"""Optional end-to-end search comparison with the public Claude-Mem product arm."""
import argparse
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
from urllib.request import urlopen

from retrieval import BIN, ROOT, reference_run, scores

MEMSEARCH = "dbbdc71053870f1663cc169d9cb1e1a0c902beff"
URL = f"https://huggingface.co/datasets/zc277584121/memsearch-memory-retrieval/resolve/{MEMSEARCH}/data"
LOCOMO = "3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376"
LOCOMO_URL = f"https://raw.githubusercontent.com/snap-research/locomo/{LOCOMO}/data/locomo10.json"


def read(path, url):
    if path:
        return path.read_bytes()
    with urlopen(url, timeout=90) as stream:
        return stream.read()


def sample(items, count):
    # Fisher-Yates with the upstream 32-bit LCG and seed.
    state = 1
    items = items.copy()
    for i in range(len(items) - 1, 0, -1):
        state = (state * 1664525 + 1013904223) % 2**32
        j = (state * (i + 1)) // 2**32
        items[i], items[j] = items[j], items[i]
    return items[:count]


def memsearch(folder, pair):
    def rows(name):
        file = name + ".jsonl"
        raw = read(folder / file if folder else None, f"{URL}/{file}")
        return [json.loads(line) for line in raw.splitlines() if line.strip()]

    def translations(name):
        file = f"memsearch-ja-{name}.json"
        return json.loads(read(folder.parent / "fixtures" / file if folder else None, f"{ROOT}/fixtures/{file}"))

    docs = rows("corpus_zh" if pair=="zh-zh" else "corpus_en")
    queries = sample(rows("queries_en"),600)
    if pair=="ja-ja":
        docs = sample(docs,200)
        labels = {d["chunk_id"] for d in docs}
        queries = [q for q in queries if q["positive_chunk_ids"] and set(q["positive_chunk_ids"])<=labels]
        data = translations("docs")
        mapping = {d["chunkId"]:d["ja"].strip() for d in data["documents"]}
        for doc in docs:
            doc["heading"],_,doc["content"] = mapping[doc["chunk_id"]].partition("\n")
        texts = {q["queryId"]:q["ja"] for q in data["queries"]}
    elif pair=="ja-en":
        texts = {q["queryId"]:q["ja"] for q in translations("queries")}
    elif pair.startswith("zh-"):
        texts = {q["query_id"]:q["query"] for q in rows("queries_zh")}
    else:
        texts = {q["query_id"]:q["query"] for q in queries}
    expected = (200,115) if pair=="ja-ja" else (955,600)
    if (len(docs),len(queries)) != expected:
        raise AssertionError("Unexpected corpus size")
    return ([(d["chunk_id"],"memsearch",d["heading"],d["content"],d["date"]) for d in docs],
            [(q["query_id"],"memsearch",texts[q["query_id"]],set(q["positive_chunk_ids"])) for q in queries])


def locomo(folder):
    raw = read(folder / LOCOMO / "locomo10.json" if folder else None, LOCOMO_URL)
    if hashlib.sha256(raw).hexdigest() != "79fa87e90f04081343b8c8debecb80a9a6842b76a7aa537dc9fdf651ea698ff4":
        raise AssertionError("Unexpected LOCOMO input")
    docs, queries = [], []
    for index, sample_data in enumerate(json.loads(raw)):
        project = f"locomo-{index}"
        convo = sample_data["conversation"]
        number = 1
        while f"session_{number}" in convo:
            date = convo[f"session_{number}_date_time"]
            hm, day = date.lower().strip().split(" on ")
            start = datetime.combine(parsedate_to_datetime(day.replace(",","")+" 00:00:00").date(),
                                     datetime.strptime(hm.replace(" ",""),"%I:%M%p").time())
            for i, turn in enumerate(convo[f"session_{number}"]):
                speaker = turn["speaker"]
                content = f"{speaker}: {turn['text']}"
                if turn.get("blip_caption"):
                    content += f" [shares {turn['blip_caption']}]"
                docs.append((f"{project}:{turn['dia_id']}",project,f"{speaker} on {date}",content,
                             (start+timedelta(seconds=i)).isoformat()+"Z"))
            number += 1
        for i, qa in enumerate(sample_data["qa"]):
            if qa["category"] in [1,2,3,4] and qa.get("evidence"):
                truth = {f"{project}:{key}" for label in qa["evidence"] for key in re.split(r"[,;\s]+",label) if key}
                queries.append((f"{project}:{i}",project,qa["question"],truth))
    # As in the original evaluator, drop references to dialogue turns that
    # aren't in the public release and omit questions without any evidence.
    available = {doc[0] for doc in docs}
    queries = [(key,p,q,truth & available) for key,p,q,truth in queries if truth & available]
    if (len(docs),len(queries)) != (5882,1535):
        raise AssertionError("Unexpected LOCOMO size")
    return docs,queries


def run(home, args):
    docs, queries = locomo(args.fixtures) if args.pair=="locomo" else memsearch(args.fixtures,args.pair)
    db = home / "benchmark.db"
    env = dict(PATH=os.environ["PATH"], HOME=str(home))
    if args.vectors:
        env.update({k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_EMBEDDING_") or k=="BLOODMEM_MIN_SIMILARITY"})
        if not env.get("BLOODMEM_EMBEDDING_URL"):
            raise SystemExit("--vectors requires a configured embedding endpoint")
    ids = [q[0] for q in queries]
    ref = reference_run()["product"][args.pair]
    if hashlib.sha256("\n".join(ids).encode()).hexdigest() != ref["sample"]:
        raise AssertionError("Different query sample")
    if args.reference:
        ref = json.loads(args.reference.read_text())
        dataset, pair = ("locomo","en-en") if args.pair=="locomo" else ("memsearch",args.pair)
        if (ref["dataset"],ref["pair"],ref["arm"]) != (dataset,pair,"product"):
            raise AssertionError("Different dataset, language pair or benchmark arm")
        if ids != [q["queryId"] for q in ref["perQuery"]]:
            raise AssertionError("Different query sample")
    if (len(docs),len(queries)) != (ref["documents"],ref["queries"]):
        raise AssertionError("Different corpus size")

    def call(tool, **kw):
        result = subprocess.run([BIN, db, tool, "-"], text=True, capture_output=True, env=env,
                                input=json.dumps(kw), timeout=120)
        if result.returncode:
            raise RuntimeError(result.stderr[:300])
        return json.loads(result.stdout)

    sessions = [dict(id=p,project=p) for p in sorted({d[1] for d in docs})]
    obs = [dict(sync_id=key,session_id=p,project=p,type="discovery",title=title,content=body,
                created_at=date,updated_at=date) for key,p,title,body,date in docs]
    call("mem_import", data=dict(sessions=sessions, observations=obs))
    if args.vectors:
        indexed = skipped = 0
        for session in sessions:
            res = subprocess.run([BIN,db,"reindex",session["project"]], env=env, text=True, capture_output=True,timeout=3600)
            if res.returncode:
                raise RuntimeError(res.stderr[:300])
            status = json.loads(res.stdout)
            indexed += status["indexed"]
            skipped += status["skipped_sensitive"]
            print(session["project"],"index",res.stdout.strip(),flush=True)
        if not indexed or indexed+skipped!=len(docs):
            raise AssertionError("Incomplete indexing run")
    values = []
    with_vectors = 0
    for _,project,query,truth in queries:
        found = call("mem_search",project=project,query=query,limit=10,compact=True) or []
        if any(o["project"]!=project for o in found):
            raise AssertionError("Wrong project")
        with_vectors += any("similarity" in o for o in found)
        values.append(scores([docs[o["id"]-1][0] for o in found],truth))
    print(args.pair,len(docs),"docs",len(values),"queries",env.get("BLOODMEM_EMBEDDING_MODEL","offline"))
    if args.vectors:
        print("Queries with vector hits",with_vectors)
        if not with_vectors:
            raise AssertionError("No semantic search results")
    failures = []
    if args.check and args.vectors and with_vectors != len(values):
        failures.append(f"vector hits missing for {len(values)-with_vectors} queries")
    for name, column in zip(("ndcg10","recall10","mrr10"),zip(*values),strict=True):
        score = statistics.mean(column)
        print(name,f"{score:.6f}",f"reference {ref[name]:.6f}")
        if args.check and score<ref[name]:
            failures.append(name)
    if failures:
        raise SystemExit("Below reference for "+", ".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, help="Local scripts/eval/.cache directory of the reference")
    parser.add_argument("--reference", type=Path, help="Product-arm JSON from Claude-Mem for the same dataset and pair")
    parser.add_argument("--pair",choices=["en-en","ja-en","zh-en","ja-ja","zh-zh","locomo"],default="en-en")
    parser.add_argument("--vectors", action="store_true", help="Send public texts and queries to the configured endpoint")
    parser.add_argument("--check", action="store_true", help="Require all three scores to meet the recorded or supplied reference")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        run(Path(root),options)
