"""Optional model-backed smoke test. Sends only the synthetic examples below."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"
SAMPLES = [
    ("Decidimos usar PostgreSQL para persistir as faturas porque precisamos de transações. "
     "Corrigi o cálculo de impostos no faturamento. Próximo passo: validar os estornos no ambiente de testes."),
    ("We discovered a regression in the refund calculations. We chose to store amounts in cents. "
     "Next, add test coverage."),
    "Olá, tudo bem?",
]


def exercise(home):
    db = home / "observations.db"
    env = {k:v for k,v in os.environ.items() if k.startswith("BLOODMEM_MODEL") or k=="PATH"}
    env.update(HOME=str(home), BLOODMEM_PROJECT="synthetic", BLOODMEM_ASYNC="1")
    if not env.get("BLOODMEM_MODEL_URL") or not env.get("BLOODMEM_MODEL"):
        raise SystemExit("Set BLOODMEM_MODEL_URL and BLOODMEM_MODEL to test the observer")

    def call(*args, **payload):
        p = subprocess.run([BIN, *args], env=env, input=json.dumps(payload), cwd=home, text=True,
                           timeout=12, capture_output=True, check=True)
        return json.loads(p.stdout) if p.stdout else None

    times = []
    for i, sample in enumerate(SAMPLES):
        start = time.perf_counter()
        call("hook","--bloodmem","codex",db,hook_event_name="Stop",session_id="demo",
             turn_id=str(i),last_assistant_message=sample)
        times.append(round(1000*(time.perf_counter()-start),1))
    call("hook","--bloodmem","codex",db,hook_event_name="SessionEnd",session_id="demo")
    print("Hook latencies (ms)", times, flush=True)
    def wait(expected):
        deadline=time.monotonic()+310
        while True:
            job=call(db,"queue")
            if job["retry"] or job["failed"] or time.monotonic()>deadline:
                raise RuntimeError(job)
            if job["saved"]+job["none"]==expected:
                return job
            time.sleep(.25)

    job=wait(len(SAMPLES))
    data=call(db,"mem_export")
    notes=data["observations"]
    if not notes or any(not any(o["content"] in sample for sample in SAMPLES[:2]) for o in notes):
        raise AssertionError("Ungrounded, empty or conversational memory")
    summary=json.loads(data["sessions"][0]["summary"])
    for key,term in [("decisions","PostgreSQL"),("completed","impostos"),("next_steps","estornos"),
                     ("decisions","cents"),("next_steps","coverage")]:
        if not any(term in line for line in summary[key]):
            raise AssertionError((key,term,summary))
    print(env["BLOODMEM_MODEL"],len(notes),"grounded observations from",job["saved"],
          "turns, no small talk, decisions, completed work and next steps verified")

    env.update(BLOODMEM_TOOL_CONTEXT="1",BLOODMEM_CAPTURE_PROMPTS="1")
    def event(name,turn,**fields):
        call("hook","--bloodmem","codex",db,hook_event_name=name,session_id="followup",turn_id=turn,**fields)

    event("PostToolUse","other",tool_name="Edit",tool_use_id="c0",tool_input={"file_path":"docs/refund.md"})
    event("PostToolUse","one",tool_name="Edit",tool_use_id="c1",tool_input={"file_path":"src/rounding.ts"})
    event("PostToolUse","one",tool_name="Bash",tool_use_id="c2",tool_input={"command":"make test"},
          tool_response={"exitCode":0,"stdout":"UNSTORED"})
    event("Stop","one",last_assistant_message="Fixed the rounding guard for invoice totals.")
    preference="Cada mudança de preço precisa de uma justificativa assinada por dois revisores."
    event("UserPromptSubmit","two",prompt=preference)
    event("Stop","two",last_assistant_message="Próximo passo: revisar os limites de reembolso.")
    event("Stop","three",last_assistant_message="Concluído: revisar os limites de reembolso.")
    event("SessionEnd","three")
    wait(len(SAMPLES)+4)
    rows=call(db,"mem_search","-",project="synthetic",query="",file="rounding.ts")
    fixes=[r for r in rows if r["type"]=="bugfix"]
    if len(fixes)!=1 or fixes[0]["details"]["files_referenced"]!=["src/rounding.ts"]:
        raise AssertionError("Missing or incorrectly attributed tool evidence")
    session=call(db,"mem_session_summary","-",session_id=fixes[0]["session_id"],project="synthetic")
    if session["next_steps"] or "Concluído" not in str(session["completed"]) or session["checks"]!=["make test passed"]:
        raise AssertionError(session)
    rules=call(db,"mem_rules","-",project="synthetic",state="pending")
    if preference not in [r["content"] for r in rules]:
        raise AssertionError("Missing user suggestion")
    print("Verified same-turn tool grounding, pending user rule and completion of an open task")

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as root:
        exercise(Path(root))
