"""Evaluate the public Claude-Mem retrieval fixtures through the real Bloodmem CLI."""
import argparse
from collections import Counter
import datetime as dt
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
from urllib.request import urlopen

REVISION = "790093ff8449a213253d6579cb4063cf0d5ddfbf"
ROOT = f"https://raw.githubusercontent.com/thedotmack/claude-mem/{REVISION}/scripts/eval"
BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"
TODAY = dt.datetime.now(dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def reference_run():
    """Aggregate scores recorded using the pinned upstream code and product settings."""
    data = json.loads(Path(__file__).with_name("claude-mem.json").read_text())
    if data["revision"] != REVISION:
        raise ValueError("Re-run the reference before changing the evaluation revision")
    return data


def load(folder, file):
    if folder:
        return json.loads((folder / file).read_text())
    with urlopen(f"{ROOT}/fixtures/retrieval/{file}", timeout=30) as f:
        return json.load(f)


def when(at):
    days, hm = at.split()
    h, m = map(int, hm.split(":"))
    return (TODAY + dt.timedelta(days=int(days), hours=h, minutes=m)).isoformat().replace("+00:00", "Z")


def scores(keys, relevant):
    positions = [i for i, key in enumerate(keys[:10], 1) if key in relevant]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(10,len(relevant))))
    return (sum(1 / math.log2(i + 1) for i in positions) / ideal,
            len(positions) / len(relevant), 1 / positions[0] if positions else 0)


def seed(corpus):
    projects = corpus["projects"]
    data = {"sessions": [], "observations": [], "prompts": []}
    for project in projects.values():
        data["sessions"].append(dict(id=project, project=project, started_at=when("-40 00:00")))
    for kind in ("observations", "summaries", "prompts"):
        for o in corpus[kind]:
            project = projects[o.get("project", "main")]
            stamp = when(o["at"])
            if kind == "summaries":
                summary = {k: v for k, v in o.items() if k not in ("at", "key", "project")}
                data["sessions"].append(dict(id=o["key"], project=project, started_at=stamp, ended_at=stamp,
                                             summary=json.dumps(summary)))
                continue
            row = dict(sync_id=o["key"], session_id=project, project=project, created_at=stamp)
            if kind == "prompts":
                row.update(content=o["text"])
            else:
                row.update(type=o["type"], title=o["title"], updated_at=stamp,
                           content=o["subtitle"] + "\n" + o["narrative"],
                           details=dict(facts=o["facts"], files_read=o.get("read", []),
                                        files_modified=o.get("changed", [])))
            data[kind].append(row)
    return data


def rule_cases(call, fixtures, counts, verbose, index):
    """Replay historical boosts and corrections through the snapshot format.

    The integration suite separately exercises recording feedback in real time.
    No expected positions or fixture keys are sent to the ranking algorithm.
    """
    now = int(time.time())
    project = "rules-evaluation"
    records = []
    for item in fixtures["items"]:
        history = []
        state = "approved"
        for entry in item["history"]:
            days, action = entry.split()
            stamp = now - int(float(days) * 86400)
            if action in ("open", "mark", "repeat"):
                history.append(stamp)
            elif action == "correction":
                history.append(-stamp)
            elif action in ("on","off"):
                state = "approved" if action=="on" else "dismissed"
            elif action != "shown":
                raise ValueError(action)
        details = dict(procedure=[item["steps"]]) if "steps" in item else {}
        records.append(dict(session_id=project, project=project, type=item["kind"], title=item["text"],
                            content=item["text"], details=details, rule_state=state, rule_history=history,
                            created_at=when("-100 00:00"), updated_at=when("-100 00:00")))
    # Reverse insertion order so ties cannot accidentally follow the answer key.
    call("mem_import",data=dict(sessions=[dict(id=project,project=project)],observations=records[::-1]))
    rules = call("mem_rules",project=project,state="approved")
    actual = [r["content"] for r in rules]
    wanted = [r["text"] for r in fixtures["items"] if not r.get("gone")]
    for item in fixtures["items"]:
        counts["top-of-mind.list"] += (item["text"] in actual) != bool(item.get("gone"))
    for i, text in enumerate(wanted):
        counts["top-of-mind.order"] += text in actual and (
            i+1 == len(wanted) or (wanted[i+1] in actual and actual.index(text)<actual.index(wanted[i+1])))
    if verbose and actual!=wanted:
        print("Rule order", [(o["content"],o["strength"]) for o in rules])
    index(project)
    keys={r["text"]:r["key"] for r in fixtures["items"]}
    lookup={r["id"]:keys[r["content"]] for r in rules}
    for prompt in fixtures["prompts"]:
        result=call("mem_context",project=project,query=prompt["text"],limit=3)
        counts["intent.answered"] += result["rule_selection"]
        chosen={lookup[i] for i in result["ids"]}
        fits=set(prompt["fits"])
        allowed=fits.union(prompt.get("also",[]))
        counts["intent.needed"] += bool(fits)
        counts["intent.hit"] += bool(fits) and fits.issubset(chosen)
        counts["intent.quiet"] += not fits and not chosen
        counts["intent.precise"] += chosen.issubset(allowed)
        if verbose and (not fits.issubset(chosen) or not chosen.issubset(allowed)):
            print("rule",prompt["key"],"wanted",sorted(fits),"got",sorted(chosen))
    print("Rule prompts without a published target",len(fixtures["prompts"]),
          "needed",counts["intent.needed"],"hit",counts["intent.hit"],
          "correct silence",counts["intent.quiet"],"no wrong rule",counts["intent.precise"],
          "selector replies",counts["intent.answered"])


def run(folder, db, vectors, verbose, check, selector, actual):
    corpus = load(folder, "memories.json")
    cases = load(folder, "cases.json")
    rules = load(folder, "top-of-mind.json")
    mode = "default" if vectors else "quick"
    reference = reference_run()[mode]
    if actual:
        live = json.loads(actual.read_text())
        if live["mode"] != mode or set(live["counts"]) != set(reference):
            raise ValueError("Reference must be the upstream result for the same mode")
        reference = live["counts"]
    env = {"HOME": str(db.parent), "PATH": os.environ["PATH"]}
    if vectors:
        env.update({k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_EMBEDDING_") or k=="BLOODMEM_MIN_SIMILARITY"})
        if not env.get("BLOODMEM_EMBEDDING_URL"):
            raise SystemExit("--vectors requires a configured embedding endpoint")

    def call(tool, **args):
        p = subprocess.run([BIN, db, tool, "-"], text=True, capture_output=True, env=env,
                           input=json.dumps(args), timeout=30)
        if p.returncode:
            raise RuntimeError(f"{tool}: {p.stderr}")
        return json.loads(p.stdout)

    def index(project):
        if not vectors:
            return {}
        p = subprocess.run([BIN,db,"reindex",project],env=env,capture_output=True,text=True,timeout=240)
        if p.returncode:
            raise RuntimeError(p.stderr)
        return json.loads(p.stdout)

    data = seed(corpus)
    call("mem_import", data=data)
    if vectors:
        total = skipped = 0
        for project in corpus["projects"].values():
            status=index(project)
            total += status["indexed"]
            skipped += status["skipped_sensitive"]
        print("Vector indexed",total,"filtered for privacy",skipped)
        if total == 0 or total+skipped != len(data["observations"]):
            raise RuntimeError(f"Only {total} observations indexed")
    counts = Counter()
    elapsed = []
    context_ms = []
    sizes = []
    groups = {}
    ranked_scores = []
    observations = {o["sync_id"]:i for i,o in enumerate(data["observations"],1)}
    by_id = {i:k for k,i in observations.items()}
    summaries = {s["id"] for s in data["sessions"] if "summary" in s}

    def timeline(case):
        project = corpus["projects"][case.get("project","main")]
        target = case.get("at")
        if target in observations:
            anchor = {"observation_id":observations[target]}
        elif target in summaries:
            anchor = {"session_id":target}
        elif target:
            anchor = {"at":when(target)}
        else:
            anchor = {"query":case["query"]}
        depth = case.get("depth",3)
        story = call("mem_timeline",project=project,project_wide=True,before=depth,after=depth,**anchor)
        if not story:
            return [], None, []
        left, focus, right = story["before"], story["focus"], story["after"]
        rows = left + ([focus] if focus else []) + right
        if any(o["project"] != project for o in rows):
            raise AssertionError(f"cross-project timeline result in {case['key']}")
        dates = [dt.datetime.fromisoformat(o["created_at"]) for o in rows]
        if dates != sorted(dates):
            raise AssertionError("out-of-order timeline")
        def key(o):
            return o.get("sync_id",o["id"]) if o else None
        return list(map(key,left)),key(focus),list(map(key,right))

    def reachable(case, found, expected):
        shown = set(found)
        if found:
            left, focus, right = timeline(dict(case,at=found[0]))
            shown.update([*left,focus,*right])
        counts["three-steps.reachable"] += set(expected).issubset(shown)

    for case in cases["search"]:
        project = corpus["projects"][case.get("project","main")]
        start = time.perf_counter()
        results = call("mem_search",query=case["query"],project=project,limit=20) or []
        elapsed.append((time.perf_counter()-start)*1000)
        if any(o["project"] != project for o in results):
            raise AssertionError(f"cross-project search result in {case['key']}")
        if vectors and case["right"] and not any("similarity" in r for r in results):
            raise AssertionError(f"missing vector hits in {case['key']}")
        keys = [o["sync_id"] for o in results]
        right = case["right"]
        start = time.perf_counter()
        context = call("mem_context",project=project,query=case["query"])
        context_ms.append((time.perf_counter()-start)*1000)
        sizes.append(len(context["context"].encode()))
        if sizes[-1]!=context["bytes"] or sizes[-1]>4000:
            raise AssertionError("incorrect context size")
        selected = [by_id[i] for i in context["ids"]]
        if not set(selected).issubset({o["sync_id"] for o in data["observations"] if o["project"]==project}):
            raise AssertionError(f"cross-project context in {case['key']}")
        if verbose:
            cosines = sorted((round(o["similarity"],3) for o in results if "similarity" in o),reverse=True)
            print("context",case["key"],cosines[:3],selected[:3])
        if not right:
            counts["noise"] += bool(keys)
            counts["extra_rows"] += len(keys)
            counts["injected"] += bool(selected)
            continue
        counts["context"] += bool(set(right).intersection(selected))
        ranked_scores.append(scores(keys, set(right)))
        counts["context.top4"] += bool(set(right).intersection(selected[:4]))
        first = bool(keys and keys[0] in right)
        top = set(right).issubset(keys[:5])
        reachable(case,keys,right)
        counts["search.first"] += first
        counts["search.top5"] += top
        group = groups.setdefault(case["group"],Counter())
        group.update(first=int(first), top5=int(top), cases=1)
        if "old" in case:
            counts["context.newest"] += set(right).issubset(selected) and not set(case["old"]).intersection(selected)
            counts["search.newest"] += all(k in keys and all(b not in keys or keys.index(k)<keys.index(b)
                                                             for b in case["old"]) for k in right)
        if verbose and not (first and top):
            print(case["key"], "wanted", right, "found", keys[:5])
    for case in cases["timeline"]:
        before, focus, after = timeline(case)
        neighbours = set(case["before"] + case["after"]).issubset(before+after+[focus])
        correct = focus==case["anchor"] if "anchor" in case else (
            before[-1:]==case["before"][-1:] and after[:1]==case["after"][:1])
        counts["timeline.anchor"] += correct
        counts["timeline.neighbours"] += neighbours
        counts["timeline.order"] += bool(before or after or focus)
        if "query" in case:
            project = corpus["projects"][case.get("project","main")]
            search = call("mem_search",project=project,query=case["query"],limit=20) or []
            reachable(case, [o["sync_id"] for o in search], [*case["before"],case["anchor"],*case["after"]])
        if verbose and not (correct and neighbours):
            print(case["key"],"wanted",case.get("anchor"),"found",before,focus,after)
    if selector:
        env.update({k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_MODEL")})
        if not env.get("BLOODMEM_MODEL_URL") or not env.get("BLOODMEM_MODEL"):
            raise SystemExit("--selector requires a chat endpoint and model")
        env["BLOODMEM_RULE_SELECTOR"]="1"
        if "BLOODMEM_RULE_TIMEOUT" in os.environ:
            env["BLOODMEM_RULE_TIMEOUT"]=os.environ["BLOODMEM_RULE_TIMEOUT"]
    rule_cases(call,rules,counts,verbose,index)
    print("Fixture",REVISION, "records",sum(len(rows) for rows in data.values())-len(corpus["projects"]))
    print("Mode",env.get("BLOODMEM_EMBEDDING_MODEL","offline"),"median CLI ms",round(statistics.median(elapsed),1))
    def p95(values):
        return round(statistics.quantiles(values,n=20,method="inclusive")[-1],1)
    print("CLI p95 search ms",p95(elapsed),"context ms",p95(context_ms),"median context bytes",statistics.median(sizes),
          "p95 bytes",p95(sizes),"correct context in first four",counts["context.top4"])
    print("Search groups", {g:dict(v) for g,v in groups.items()})
    print("Mean ranking metrics",dict(zip(("ndcg10","recall10","mrr10"),
          (round(statistics.mean(col),4) for col in zip(*ranked_scores)),strict=True)))
    print("Unanswered queries returning at least one result",counts["noise"],"total rows",counts["extra_rows"])
    print("Prompt context containing a correct answer",counts["context"],"irrelevant injections",counts["injected"])
    print("Prompt context with current answer and no superseded alternative",counts["context.newest"])
    for k in reference:
        source = "run" if actual else "recorded"
        print(f"{k:30} Bloodmem {counts[k]:2}    Claude-Mem {source} {reference[k]:2}")
    if check:
        failures = [k for k in reference if counts[k]<reference[k]]
        if counts["injected"]:
            failures.append("irrelevant automatic context")
        if selector and (counts["intent.answered"] < 27 or counts["intent.hit"] < 15 or counts["intent.quiet"] < 10):
            failures.append("unavailable or inaccurate rule selector")
        if counts["context"] < reference["search.first"]:
            failures.append("automatic context recall")
        if counts["context.newest"] < sum("old" in c for c in cases["search"]):
            failures.append("contradictory or missing current decision")
        if failures:
            raise SystemExit("Below threshold: "+", ".join(failures))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, help="Read the upstream JSON files locally instead of downloading")
    parser.add_argument("--reference", type=Path, help="Use a matching result from the upstream --json option")
    parser.add_argument("--vectors", action="store_true", help="Send the synthetic corpus and queries to the configured model")
    parser.add_argument("--selector",action="store_true",help="Allow the chat provider to select approved rules on the synthetic prompts")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--check", action="store_true", help="Require all nine reference counts and no irrelevant injections")
    options=parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        run(options.fixtures,Path(root)/"test.db",options.vectors,options.verbose,options.check,options.selector,options.reference)
