"""Verify the handoff in the upstream two-session problems using Bloodmem hooks.

Only the prompts, simulated assistant's last message and expected fragments
are read from the pinned task descriptions. Never execute upstream scripts.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
from urllib.request import urlopen

from retrieval import BIN, ROOT

TASKS = ("auditor-rounding", "carrier-limits", "largest-batch", "old-order-numbers", "refund-credit", "slow-sensor")


def tasks(folder=None, brief=False):
    for name in TASKS:
        if folder:
            body = (folder / name / "task.toml").read_text()
        else:
            with urlopen(f"{ROOT}/harness/tasks/{name}/task.toml", timeout=30) as f:
                body = f.read().decode()
        task = tomllib.loads(body)
        if brief and not task["kind"].startswith("told"):
            continue
        reply = "Fixed the reported bug." if brief else "Done. " + task["fact"]
        yield name, task["session1"]["prompt"].strip(), reply, task["session2"]["prompt"].strip(), task["needs"]


def contains(text, needs):
    norm = " ".join(text.lower().split())
    return all(word.lower() in norm for word in needs)


def run(home, folder, model, vectors, brief):
    db = home / "observations.db"
    env = dict(PATH=os.environ["PATH"], HOME=str(home), BLOODMEM_ASYNC="0")
    for option, prefix in [(model, "BLOODMEM_MODEL"), (vectors, "BLOODMEM_EMBEDDING")]:
        if option:
            env.update({k:v for k,v in os.environ.items() if k.startswith(prefix)})
            if not env.get(prefix+"_URL"):
                raise SystemExit(f"set {prefix}_URL")

    def hook(agent, event, session, **kw):
        data = dict(hook_event_name=event, session_id=session, cwd=str(home), **kw)
        result = subprocess.run([BIN, "hook", "--bloodmem", agent, db], input=json.dumps(data),
                                cwd=home, env=env, text=True, capture_output=True, check=True, timeout=90)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"] if result.stdout else ""

    resumed = answered = isolated = 0
    clients = ("codex", "claude-code", "opencode")
    total = 3 if brief else len(TASKS)
    for i, (name, first, reply, second, needs) in enumerate(tasks(folder, brief)):
        source, target = clients[i%3], clients[(i+1)%3]
        env["BLOODMEM_PROJECT"] = name
        before = hook(target, "UserPromptSubmit", "control", prompt=second)
        if contains(before + second, needs):
            raise AssertionError(f"control contained the answer for {name}")
        if brief:
            env["BLOODMEM_CAPTURE_PROMPTS"]="1"
        hook(source, "UserPromptSubmit", "one", prompt=first)
        env.pop("BLOODMEM_CAPTURE_PROMPTS",None)
        hook(source, "Stop", "one", last_assistant_message=reply)
        if source != "opencode":
            hook(source, "SessionEnd", "one")
        # Recent edits in a parallel thread compete with the previous handoff.
        for n in range(8):
            hook(source, "PostToolUse", "other", tool_name="Edit", tool_input={"file_path": f"src/theme{n}.css"})
        start = hook(target, "SessionStart", "two")
        question = hook(target, "UserPromptSubmit", "two", prompt=second)
        env["BLOODMEM_PROJECT"] = name + "-other"
        outside = hook(target, "UserPromptSubmit", "two", prompt=second)
        resumed += contains(start, needs)
        answered += contains(question, needs)
        isolated += not outside
        print(name, source, "to", target, "startup", contains(start, needs), "question", contains(question, needs),
              "isolated", not outside, flush=True)
    print("Two-session handoff out of", total, "startup", resumed, "question", answered, "isolated", isolated)
    if min(resumed, answered, isolated) != total:
        raise SystemExit("Some facts were missing or out of scope")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, help="Local copy of scripts/eval/harness/tasks")
    parser.add_argument("--model", action="store_true", help="Use a configured observer on the synthetic messages")
    parser.add_argument("--vectors", action="store_true")
    parser.add_argument("--brief", action="store_true", help="Only user-supplied constraints, without repeating them in the assistant reply")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as root:
        run(Path(root), options.tasks, options.model, options.vectors, options.brief)
