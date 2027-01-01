"""Local stdio search comparison using Etch's pinned harness. See README.md."""
from contextlib import ExitStack
from datetime import date
import json
import math
import os
from pathlib import Path
import random
from statistics import median
import sys
import time

from core.footprint import resident_megabytes
from core.machine import ActivityRecorder, describe_machine
from core.payloads import QUESTIONS, SEED_MEMORIES, read_json
from core.sandbox import Sandbox
from phases.recall import score_recall, seed_memories
from tools.adapter import Adapter, McpSession
from tools.registry import load_tool

TOOLS = ("bloodmem", "etch", "etch_words", "engram", "mcp_memory", "claude_mem", "basic_memory")
PASSES = 6


class Bloodmem(Adapter):
    def mcp_command(self, sandbox):
        return [os.environ["BLOODMEM_BIN"], str(Path(sandbox.home) / "memory.db"), "mcp"]


class BloodSession(McpSession):
    def save(self, title, body, kind):
        self.mcp.call("mem_save", dict(session_id="bench", title=title, content=body, type=kind))

    def search(self, query, limit):
        rows = self.mcp.call("mem_search", dict(project=self.project, query=query, limit=limit))
        return [row["title"] + "\n" + row["content"] for row in json.loads(rows) or []]


def prepare(name, stack):
    box = Sandbox(name + "-" + Path(os.environ["ETCH_BENCH_ROOT"]).name)
    Path(box.folder).mkdir(parents=True, exist_ok=False)
    box.create()
    if name == "bloodmem":
        session = BloodSession(Bloodmem(), box, "shoplane")
        session.mcp.call("mem_session_start", dict(id="bench", project=session.project))
    else:
        tool = load_tool(name)
        if name.startswith("etch"):
            # Etch v0.2.0 requires this location for init.
            tool.binary = lambda sb: os.path.join(sb.home, ".etch", "bin", "etch")
        if name == "claude_mem":
            stack.callback(box.kill_processes)  # Its worker outlives the stdio process.
        tool.configure(box)
        tool.install(box)
        session = tool.session(box, "shoplane")
    stack.callback(session.close)
    seed_memories(session)
    if name == "bloodmem":
        assert json.loads(session.mcp.call("mem_stats", {}))["total_observations"] == 42
    return session


def compare(sessions):
    questions = read_json(QUESTIONS)
    assert len(questions) == 36 and len(read_json(SEED_MEMORIES)) == 42
    results = {}
    for name, session in sessions.items():
        score = score_recall(session)  # One full warm-up pass, outside the timer.
        assert score["hits_in_top_5"] > 0, name
        results[name] = dict(recall=score, search_ms=[])
        print(name, score["hits_in_top_5"], file=sys.stderr)

    rng = random.Random(7)
    activity = ActivityRecorder()
    for _ in range(PASSES):
        for question in questions:
            for name in rng.sample(TOOLS, len(TOOLS)):
                start = time.perf_counter_ns()
                rows = sessions[name].search(question["question"], 5)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                assert len(rows) <= 5, name
                results[name]["search_ms"].append(round(elapsed, 4))
            activity.sample()

    for name, session in sessions.items():
        samples = sorted(results[name]["search_ms"])
        assert len(samples) == PASSES * len(questions) and samples[0] > 0
        pss = resident_megabytes(session.sandbox.process_ids())
        assert pss > 0, name
        results[name].update(p50_ms=round(median(samples), 2),
                             p95_ms=round(samples[math.ceil(0.95 * len(samples)) - 1], 2),
                             pss_mib=pss)
    return dict(date=str(date.today()), machine=describe_machine(), activity=activity.summarize(),
                passes=PASSES, tools=results)


if __name__ == "__main__":
    with ExitStack() as stack:
        sessions = {}
        for name in TOOLS:
            print("Preparing", name, file=sys.stderr, flush=True)
            sessions[name] = prepare(name, stack)
        print(json.dumps(compare(sessions)))
