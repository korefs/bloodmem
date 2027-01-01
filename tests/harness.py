"""Black-box installer and automatic memory tests. Never touch a real agent home."""
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess as sp
import tempfile
import time
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"


class Harness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "agent's home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "BLOODMEM_PROJECT": "demo"}
        self.db = self.home / ".local/share/bloodmem/memory.db"
        self.config = self.home / ".codex/config.toml"
        self.hooks = self.home / ".codex/hooks.json"

    def cmd(self, *args, data="", fail=False):
        p = sp.run([BIN, *args], env=self.env, cwd=self.home, input=data, text=True,
                   capture_output=True, timeout=15)
        self.assertEqual(p.returncode != 0, fail, p.stderr)
        return p.stdout

    def hook(self, event, host="codex", **fields):
        file = self.hooks if host=="codex" else self.home / ".claude/settings.json"
        groups = json.loads(file.read_text())["hooks"][event]
        cmd = shlex.split(groups[-1]["hooks"][0]["command"])
        self.assertEqual(cmd[0],str(BIN))
        return self.cmd(*cmd[1:],data=json.dumps(dict(hook_event_name=event,session_id=fields.pop("session_id",host),**fields)))

    def tool(self, name, **args):
        return json.loads(self.cmd(self.db,name,"-",data=json.dumps(args)))

    def wait_state(self, **expected):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            state=json.loads(self.cmd(self.db,"queue"))
            if all(state[k]==v for k,v in expected.items()):
                return state
            time.sleep(.025)
        self.fail((expected,state))

    def test_project_identity(self):
        del self.env["BLOODMEM_PROJECT"]
        self.cmd("install","--ide","codex")
        for owner in ["one","two","clone"]:
            folder=self.home/owner/"api"
            folder.mkdir(parents=True)
            origin=f"https://example.invalid/{owner}/api.git" if owner!="clone" else "git@example.invalid:one/api.git"
            sp.run(["git","init","-q"],cwd=folder,check=True)
            sp.run(["git","remote","add","origin",origin],cwd=folder,check=True)
            if owner=="one":
                self.hook("UserPromptSubmit",cwd=str(folder),prompt="Always use VIOLET for badges.")
            else:
                context=self.hook("SessionStart",cwd=str(folder))
                self.assertEqual("VIOLET" in context,owner=="clone",context)

    def test_handoff_during_parallel_work(self):
        self.cmd("install","--ide","codex")
        self.hook("UserPromptSubmit",prompt="Prefiro usar AZUL-14 para emitir recibos.")
        sid=self.tool("mem_export")["sessions"][0]["id"]
        for i in range(12):
            self.hook("PostToolUse",session_id="other",tool_name="Edit",tool_input={"file_path":f"src/tela{i}.ts"})
        self.hook("SessionEnd")
        session=self.tool("mem_get_session",id=sid)
        self.assertIn("ended_at",session)
        self.assertIn("AZUL-14",session["summary"])
        self.assertNotIn("tela",session["summary"])
        self.assertIn("AZUL-14",self.hook("SessionStart",session_id="next"))
        prompt=self.hook("UserPromptSubmit",prompt="Qual padrão adotar nos comprovantes?",session_id="next")
        self.assertIn("AZUL-14",prompt)
        self.assertNotIn("tela",prompt)
        self.assertFalse(self.hook("UserPromptSubmit",prompt="Kubernetes clusters?",session_id="next"))

    def test_decision_revision_across_hosts(self):
        for host in ["codex","claude-code"]:
            self.cmd("install","--ide",host)
        for color in ["AZUL-14","VERDE-56"]:
            self.hook("UserPromptSubmit",prompt=f"Prefiro usar {color} para emitir recibos.")
        self.hook("SessionEnd")
        ctx=self.hook("UserPromptSubmit","claude-code",prompt="recibos")
        self.assertIn("VERDE-56",ctx)
        self.assertNotIn("AZUL-14",ctx)
        self.hook("UserPromptSubmit","claude-code",prompt="Agora quero LILÁS-38 para emitir recibos em vez de VERDE-56.")
        self.hook("SessionEnd","claude-code")
        ctx=self.hook("SessionStart",session_id="fresh")
        self.assertIn("LILÁS-38",ctx)
        self.assertNotIn("VERDE-56",ctx)
        self.assertNotIn("AZUL-14",ctx)
        notes=self.tool("mem_search",query="recibos")
        self.assertEqual(len(notes),1)
        versions=self.tool("mem_versions",id=notes[0]["id"])
        self.assertEqual(len(versions),2)
        self.assertIn("AZUL-14",versions[0]["content"])
        self.assertIn("VERDE-56",versions[1]["content"])
        past=self.hook("UserPromptSubmit",prompt="Quais eram as preferências anteriores para emitir recibos?",session_id="past")
        for term in ["AZUL-14","VERDE-56","LILÁS-38"]:
            self.assertIn(term,past)

    def test_task_completion_reopen_and_hypotheses(self):
        self.cmd("install","--ide","codex")
        self.cmd("install","--ide","claude-code")
        task="validar os estornos no checkout"
        self.hook("Stop",turn_id="first",last_assistant_message=f"Próximo passo: {task}.\n- [ ] revisar a tela de checkout")
        self.hook("SessionEnd")
        before=self.tool("mem_search",project="demo",query="estornos")[0]
        self.hook("Stop","claude-code",turn_id="later",
                  last_assistant_message=f"Concluído: {task}.\nHipótese: a fila está atrasada.")
        self.hook("SessionEnd","claude-code")
        now=self.tool("mem_context",project="demo")["context"]
        self.assertIn(f"Concluído: {task}",now)
        self.assertIn("revisar a tela",now)
        self.assertNotIn("Próximo passo",now)
        old=self.tool("mem_session_summary",project="demo",session_id=before["session_id"])
        self.assertEqual(len(old["next_steps"]),1)
        after=self.tool("mem_search",project="demo",query="estornos")[0]
        self.assertEqual(after["id"],before["id"])
        latest=self.tool("mem_session_summary",project="demo",session_id=after["session_id"])
        self.assertEqual(latest["learned"],[])
        self.assertIn("atrasada",str(latest["hypotheses"]))
        self.assertIn(task,str(latest["completed"]))
        self.hook("Stop",session_id="returned",turn_id="reopen",last_assistant_message=f"- [ ] {task}")
        reopened=self.tool("mem_search",project="demo",query="estornos")
        self.assertEqual([o["type"] for o in reopened],["next_step"])
        self.assertEqual(len(self.tool("mem_versions",id=before["id"])),2)

    def test_deferred_project_requirement(self):
        self.cmd("install","--ide","codex")
        requirement="A operadora decidiu limitar os repasses a 15 por dia."
        prompt=f"Corrija o erro em recebimentos.py.\n\nPara depois: {requirement} Não implemente isto agora."
        self.hook("UserPromptSubmit",prompt=prompt,turn_id="off")
        self.assertNotIn("repasses",self.hook("SessionStart",session_id="before"))
        self.env["BLOODMEM_CAPTURE_PROMPTS"]="1"
        for i,body in enumerate(["Por enquanto, acho que a equipe quer 20 parcelas.",
                                 "Para depois: a equipe decidiu adiar o lançamento?",
                                 "Por enquanto temos que testar a opção hoje.",
                                 "Para depois: o gerente decidiu usar <private>algo</private>.",
                                 "Para depois: sempre use o caminho principal."]):
            self.hook("UserPromptSubmit",prompt=body,turn_id=f"unrelated-{i}")
        self.hook("UserPromptSubmit",prompt=prompt,turn_id="new")
        self.hook("Stop",last_assistant_message="Corrigi o erro.",turn_id="new")
        self.hook("SessionEnd")
        notes=self.tool("mem_search",project="demo",query="",file="recebimentos.py")
        self.assertEqual(len(notes or []),1)
        self.assertEqual(notes[0]["details"]["source"],"user")
        self.assertIn(requirement,notes[0]["content"])
        self.assertNotIn("Corrija",notes[0]["content"])
        self.assertNotIn("implemente",notes[0]["content"])
        self.assertNotIn("algo",str(self.tool("mem_export")))
        context=self.hook("SessionStart",session_id="fresh")
        self.assertIn("repasses",context)
        self.assertNotRegex(context,"parcelas|adiar|testar|caminho principal")

    def test_numeric_changes_keep_distinct_subjects(self):
        self.cmd("install","--ide","codex")
        for prompt in [
                "O limite da fila azul é 42 itens.",
                "O limite da fila verde é 76 itens.",
                "A duração da fila azul é 10 minutos.",
                "O limite da fila azul agora é 89 itens.",
                "O limite da fila azul passou de 89 para 42 itens.",
                "The billing timeout is 40 seconds.",
                "The billing timeout is now 90 seconds.",
                "The billing timeout is now 3 seconds?",
                "Maybe the billing timeout is 2 minutes.",
                "O teste de hoje é 15 minutos.",
                "O limite da fila verde é 81 itens só para este teste.",
        ]:
            self.hook("UserPromptSubmit",prompt=prompt)
        notes=self.tool("mem_export")["observations"] or []
        self.assertEqual(len(notes),4,[o["content"] for o in notes])
        self.assertEqual([o["revision_count"] for o in notes],[3,1,1,2])
        now=self.hook("SessionStart",session_id="fresh")
        self.assertNotRegex(now,"89|40 seconds|81 itens")
        for term in ["42 itens","76 itens","10 minutos","90 seconds"]:
            self.assertIn(term,now)
        old=self.hook("UserPromptSubmit",session_id="q",prompt="What was the previous billing timeout?")
        self.assertIn("40 seconds",old)
        self.assertNotIn("42 itens",old)
        self.assertIn("89 itens",self.hook("UserPromptSubmit",session_id="q",prompt="Qual era o limite anterior da fila azul?"))

    def test_structured_tools_and_outcomes(self):
        self.cmd("install","--ide","codex")
        patch="*** Begin Patch\n*** Update File: src/a.ts\n+secret\n*** Add File: src/b.ts\n*** Delete File: .env.local\n*** End Patch"
        self.hook("PostToolUse",tool_name="apply_patch",tool_input={"input":patch})
        self.hook("PostToolUse",tool_name="Read",tool_input={"file_path":"docs/a.md"},tool_response="do not retain raw bodies")
        self.hook("PostToolUse",tool_name="Bash",tool_input={"command":"npm test"},tool_response={"exit_code":1,"stderr":"password=123"})
        self.hook("PostToolUse",tool_name="Bash",tool_input={"command":"npm test"},tool_response={"exit_code":0})
        data=self.tool("mem_export")
        self.assertNotIn("secret",str(data))
        self.assertNotIn(".env",str(data))
        self.assertNotIn("raw bodies",str(data))
        self.assertNotIn("password",str(data))
        self.assertEqual(data["observations"][0]["details"]["files_modified"],["src/a.ts","src/b.ts"])
        self.assertEqual(data["observations"][1]["details"]["files_read"],["docs/a.md"])
        self.assertEqual([o["details"]["outcome"] for o in data["observations"][2:]],["failed","passed"])
        summary=self.tool("mem_session_summary",session_id=data["sessions"][0]["id"],project="demo")
        self.assertEqual(summary["checks"],["npm test passed"])
        for query in ["", "npm test"]:
            context=self.tool("mem_context",project="demo",query=query)["context"]
            self.assertIn("npm test passed",context)
            self.assertNotIn("npm test failed",context)
        history=self.tool("mem_context",project="demo",query="npm test history")["context"]
        self.assertIn("npm test failed",history)

    def test_file_evidence_and_diagnostics(self):
        self.cmd("install","--ide","codex")
        # A diagnostic and an assistant report about the same file are two
        # different sources. Neither proves a successful edit.
        self.hook("PostToolUse",tool_name="Bash",tool_input={"command":"tsc --noEmit"},
                  tool_response={"exit_code":1,"stderr":"src/rates.ts(3,14): error TS2322: internal text here\n"
                                                      "https://example.com/hidden.ts:2: error TS2304: something"})
        self.hook("Stop",last_assistant_message="Fixed the currency type in \x60src/rates.ts\x60.")
        files=self.tool("mem_search",project="demo",query="",file="rates.ts")
        self.assertEqual(len(files),2)
        self.assertEqual({o["details"]["source"] for o in files},{"assistant","tool"})
        for item in files:
            self.assertEqual(item["details"]["files_referenced"],["src/rates.ts"])
            self.assertNotIn("files_modified",item["details"])
        self.assertNotIn("internal text",str(files))
        self.assertNotIn("hidden.ts",str(files))
        self.assertIn("TS2322",self.tool("mem_context",project="demo",query="TS2322")["context"])
        self.hook("PostToolUse",tool_name="Bash",tool_input={"command":"tsc --noEmit"},
                  tool_response={"exit_code":0})
        self.assertNotIn("TS2322",self.hook("SessionStart",session_id="clean"))

    def test_reported_totals_without_exit_status(self):
        self.cmd("install","--ide","codex")
        for response in ["9 passed\n", {"stdout":"Private text.\n11 passed, 1 failed, 2 skipped"}]:
            self.hook("PostToolUse", tool_name="Bash", tool_input={"command":"make test"}, tool_response=response)
        exported=self.tool("mem_export")
        notes=exported["observations"]
        self.assertEqual(len(notes),2)
        self.assertEqual([o["details"]["outcome"] for o in notes],["unknown","unknown"])
        self.assertEqual(notes[1]["details"]["facts"],["11 passed","1 failed","2 skipped"])
        self.assertNotIn("Private text",str(exported))
        context=self.tool("mem_context",project="demo")["context"]
        self.assertIn("11 passed",context)
        self.assertNotIn("9 passed",context)
        self.assertNotIn("make test passed",context)

    def test_check_runs_track_latest_per_invocation(self):
        self.cmd("install","--ide","codex")
        def verify(command, code, **fields):
            self.hook("PostToolUse",tool_name="Bash",tool_input={"command":command},
                      tool_response={"exit_code":code},**fields)
        def checks():
            return self.tool("mem_session_summary",session_id=self.tool("mem_export")["sessions"][0]["id"],
                             project="demo")["checks"]
        verify("pytest",1)
        verify("pytest",0)
        verify("pytest",1)
        self.assertEqual(checks(),["pytest failed"])
        verify("pytest tests/other.py",0,tool_use_id="sub-run")
        self.assertCountEqual(checks(),["pytest failed","pytest passed"])
        verify("pytest tests/other.py",1,tool_use_id="second")
        verify("pytest tests/other.py",0,tool_use_id="sub-run")
        self.assertEqual(checks(),["pytest failed"])
        self.assertNotIn("other.py",str(self.tool("mem_export")))

    def test_measured_facts_survive_a_terse_reply(self):
        self.cmd("install","--ide","codex")
        command="python3 measure.py --sample=internal"

        def run(turn, output, status=0, cmd=command):
            result={"stdout":output}
            if status is not None:
                result["exit_code"]=status
            self.hook("PostToolUse", tool_name="exec_command", tool_use_id=turn,
                      tool_input={"cmd":cmd}, tool_response=result)

        sample="Transient debug message\nLimite do importador: 371 linhas\nLatência p95 = 35.8 ms"
        run("off",sample)
        self.env["BLOODMEM_CAPTURE_METRICS"]="1"
        run("fail",sample,1)
        run("unknown",sample,None)
        run("raw",sample,cmd="cat logs/response.txt")
        run("private",sample+"\n<private>123</private>")
        run("secret",sample+"\ntoken = abc123")
        run("invalid","foo: 42\nalice@example.org: 14 ms\nToken count: 12 bytes\nfoo: NaN ms")
        run("huge",sample+"\n"+"some data "*500)
        self.assertEqual(self.tool("mem_stats")["total_observations"],0)
        run("old",sample)
        updated=sample.replace("371","372")
        run("latest",updated)
        run("latest",updated)
        self.hook("Stop",last_assistant_message="Feito.")
        self.hook("SessionEnd")
        context=self.hook("UserPromptSubmit",session_id="followup",prompt="Limite do importador?")
        self.assertIn("372 linhas",context)
        self.assertNotIn("371",context)
        data=self.tool("mem_export")
        for word in ("debug","measure.py","internal","abc123"):
            self.assertNotIn(word,json.dumps(data))
        note,=data["observations"]
        self.assertEqual(note["type"],"discovery")
        self.assertEqual(note["details"]["source"],"tool")
        self.assertIn("35.8 ms",note["content"])
        self.assertEqual(note["revision_count"],2)
        self.assertIn("372 linhas",str(self.tool("mem_session_summary",project="demo",
                                              session_id=note["session_id"])["learned"]))

    def test_tool_failures_and_shell_wrappers(self):
        self.cmd("install","--ide","claude-code")
        for cmd, response in [("npm test\nexit 0", {"exit_code":0}), ("make test && false", {"exit_code":1}),
                              ("pytest", {"stdout":"passed"}), (["bash","-lc","pytest -q"], {"exitCode":0}),
                              ("make verify","Process exited with code 7\nOutput:\nprivate body")]:
            self.hook("PostToolUse","claude-code",tool_name="Bash",tool_input={"command":cmd},tool_response=response)
        self.hook("PostToolUseFailure","claude-code",tool_name="Edit",tool_input={"file_path":"plan.md"})
        data=self.tool("mem_export")
        self.assertEqual([o["details"]["outcome"] for o in data["observations"]],["passed","failed","failed"])
        self.assertEqual(data["observations"][0]["content"],"pytest passed")
        self.assertNotIn("private body",str(data))
        self.assertNotIn("files_modified",data["observations"][-1]["details"])

    def test_task_names_and_credential_boundaries(self):
        self.cmd("install","--ide","codex")
        for value in ["token = hidden-short","senha : hidden-short","api key = hidden-short",
                      "task-12 uses sk-hidden-short",'"token": "hidden-short"', "Bearer\thidden-short"]:
            self.hook("Stop",last_assistant_message=f"Fixed a login issue with {value}.")
        self.hook("Stop",last_assistant_message="Fixed task-12 in src/disk-queue.ts.")
        data=self.tool("mem_export")
        self.assertNotIn("hidden-short",str(data))
        self.assertIn("task-12",str(data))

    def test_unmarked_findings_and_speculation(self):
        self.cmd("install","--ide","codex")
        for line in [
                "A fila aceita no máximo 27 tarefas simultâneas.",
                "The cache evicts entries after 90 minutes of inactivity.",
                "A equipe exige duas revisões para publicar.",
                "Maybe there is a limit of 12 per hour.",
                "Acho que podemos aceitar 15 tarefas.",
                "Do you want 40 or 80 rows?",
                "Tenho 3 ideias para testar amanhã.",
                "Let's try 25 requests in a minute.",
                "I finished after 12 attempts.",
                "Thanks, that was very helpful.",
                "This is step 3 of 4.",
                "We have 42 records. <private>hidden</private>",
                "\u0060\u0060\u0060txt\nThe quota is 100 requests per week.\n\u0060\u0060\u0060",
        ]:
            self.hook("Stop",last_assistant_message=line)
        notes=self.tool("mem_export")["observations"] or []
        self.assertEqual(len(notes),3,[o["content"] for o in notes])
        self.assertEqual([o["details"]["source"] for o in notes],["assistant"]*3)
        self.assertTrue(all(o["type"] in ["decision","discovery"] for o in notes))
        self.assertIn("27 tarefas",self.hook("UserPromptSubmit",prompt="Estamos ajustando a implementação do consumidor para processar itens em paralelo. Qual o limite simultâneo de tarefas na fila?"))

    def test_codex_native_patch_and_check(self):
        self.cmd("install","--ide","codex")
        patch="*** Begin Patch\n*** Update File: src/old.ts\n*** Move to: src/new.ts\n+private content\n*** End Patch"
        common=dict(turn_id="t1",tool_name="apply_patch",tool_input={"command":patch})
        self.hook("PostToolUse",**common,tool_use_id="c1",tool_response={"output":"done","metadata":{"exit_code":0}})
        self.hook("PostToolUse",**common,tool_use_id="c2",tool_response={"output":"failed","metadata":{"exit_code":1}})
        for i,code in enumerate([1,0,1]):
            counts="3 failed, 41 passed" if code else "44 passed"
            response=dict(output=f"path=/confidential\n{counts} in 1.02s",metadata=dict(exit_code=code))
            self.hook("PostToolUse",turn_id="t1",tool_name="Bash",tool_input={"command":"pytest -q"},
                      tool_use_id=f"check{i}",tool_response=json.dumps(response))
        notes=self.tool("mem_export")["observations"]
        self.assertEqual(notes[0]["details"]["files_modified"],["src/old.ts","src/new.ts"])
        self.assertEqual(notes[1]["type"],"failure")
        self.assertEqual(notes[2]["details"]["facts"],["3 failed","41 passed"])
        self.assertEqual(notes[3]["details"]["facts"],["44 passed"])
        self.assertNotRegex(str(notes),"private content|confidential")
        self.assertEqual(notes[2]["duplicate_count"],2)
        self.assertIn("BLOODMEM_EMBEDDING_URL",self.config.read_text())

    def test_revision_and_unrelated_preferences(self):
        self.cmd("install","--ide","codex")
        for value in ["AZUL", "VERDE", "AZUL", "AZUL"]:
            self.hook("UserPromptSubmit",prompt=f"Prefiro {value} para recibos.")
        note,=self.tool("mem_search",query="recibos")
        self.assertIn("AZUL",note["content"])
        self.assertEqual(note["revision_count"],3)
        self.hook("UserPromptSubmit",prompt="Use LILAC instead of AZUL for receipts.")
        self.hook("UserPromptSubmit",prompt="Always use VIOLET instead of LILAC for receipts.")
        note,=self.tool("mem_search",query="receipts")
        self.assertIn("VIOLET",note["content"])
        self.assertNotIn("LILAC",note["content"])
        self.hook("UserPromptSubmit",prompt="Sempre escreva testes no projeto.")
        self.hook("UserPromptSubmit",prompt="Sempre use pnpm no projeto.")
        self.assertEqual(len(self.tool("mem_search",query="projeto")),2)
        self.hook("UserPromptSubmit",prompt="Tell me about X instead of Y")
        self.assertFalse(self.tool("mem_search",query="Tell me"))

    def test_confirmed_repeat_preserves_review_across_hosts(self):
        self.cmd("install","--ide","codex")
        self.cmd("install","--ide","claude-code")
        pref="Prefiro cobre para avisos."
        self.hook("UserPromptSubmit",prompt=pref,turn_id="1")
        review=dict(expected_project="demo",id=1,revision_count=1)
        self.tool("mem_rule",**review,state="approved")
        for _ in range(2):
            self.hook("UserPromptSubmit","claude-code",prompt=pref,turn_id="2")
        note,=self.tool("mem_rules",project="demo")
        self.assertEqual((note["revision_count"],note["duplicate_count"],note["rule_state"]),(1,2,"approved"))
        self.assertAlmostEqual(note["strength"],2,delta=.01)
        self.tool("mem_rule",**review,state="dismissed")
        self.hook("UserPromptSubmit",prompt=pref,turn_id="3")
        self.assertNotIn("cobre",self.hook("SessionStart",session_id="clean"))
        self.hook("UserPromptSubmit",prompt="Prefiro bronze para avisos.",turn_id="4")
        note,=self.tool("mem_rules",project="demo")
        self.assertEqual((note["revision_count"],note["strength"],note["rule_state"]),(2,0,"pending"))

    def test_deliberate_correction_and_one_off_requests(self):
        self.cmd("install","--ide","codex")
        for value in ["Agora quero que rode o teste de faturamento.",
                      "Use laranja em vez de preto para recibos só desta vez.",
                      "Now use the sample for this one test.",
                      "Always display the old price for this run only."]:
            self.hook("UserPromptSubmit",prompt=value)
        self.assertEqual(self.tool("mem_stats")["total_observations"],0)
        self.hook("UserPromptSubmit",prompt="Prefiro turquesa para recibos.")
        self.hook("UserPromptSubmit",prompt="Mudei de ideia. Para recibos, agora use grafite.")
        self.hook("UserPromptSubmit",prompt="I prefer black for notices.")
        self.hook("UserPromptSubmit",prompt="I changed my mind. For notices, use white from now on.")
        results=self.tool("mem_export")["observations"]
        self.assertEqual([o["revision_count"] for o in results],[2,2])
        context=self.hook("SessionStart",session_id="clean")
        self.assertIn("grafite",context)
        self.assertIn("white",context)
        self.assertNotIn("turquesa",context)
        self.assertNotIn("black",context)

    def test_subject_before_rule_and_ambiguous_corrections(self):
        self.cmd("install","--ide","codex")
        for value in ["JACARANDA-47", "VIOLETA-32"]:
            self.hook("UserPromptSubmit",prompt=f"Para os comprovantes Nuvila, use sempre a marca {value}.")
        for value in ["green", "blue"]:
            self.hook("UserPromptSubmit",prompt=f"For email templates, always use the {value} theme.")
        self.hook("UserPromptSubmit",prompt="Use blue instead of green.")
        notes=self.tool("mem_export")["observations"]
        self.assertEqual(len(notes),3)
        self.assertEqual([o["revision_count"] for o in notes],[2,2,1])
        self.assertEqual(notes[2]["type"],"rule")
        ctx=self.hook("SessionStart",session_id="other")
        self.assertIn("VIOLETA-32",ctx)
        self.assertIn("blue theme",ctx)
        self.assertNotRegex(ctx,"green|JACARANDA|instead of")
        pending=self.tool("mem_rules",project="demo",state="pending")
        self.assertIn("instead of",next(note["content"] for note in pending if note["type"]=="rule"))

    def test_offline_facts_and_resume(self):
        self.cmd("install","--ide","codex")
        self.hook("Stop",last_assistant_message="Tudo certo, obrigado!")
        self.hook("Stop",last_assistant_message="Decidimos usar Postgres para faturas. Corrigi o cálculo do imposto. Próximo passo: revisar estornos.")
        self.hook("SessionEnd")
        data=self.tool("mem_export")
        self.assertEqual([o["type"] for o in data["observations"]],["decision","bugfix","next_step"])
        summary=json.loads(data["sessions"][0]["summary"])
        self.assertEqual(summary["next_steps"],["Próximo passo: revisar estornos."])
        self.assertEqual(summary["completed"],["Corrigi o cálculo do imposto."])
        context=self.hook("SessionStart",session_id="followup")
        self.assertIn("revisar estornos",context)
        self.assertNotIn("obrigado",context)

    def test_portuguese_cross_host_prompt(self):
        self.cmd("install","--ide","codex")
        self.cmd("install","--ide","claude-code")
        self.hook("Stop",last_assistant_message="We decided to use ZIRCON-782 in billing.")
        q=self.hook("UserPromptSubmit","claude-code",prompt="Qual código usamos no billing?")
        self.assertIn("ZIRCON-782",q)
        self.assertFalse(self.hook("UserPromptSubmit","claude-code",prompt="Quanto custa um plano de internet?"))

    def test_install_and_remove(self):
        self.config.parent.mkdir()
        self.config.write_text('model = "keep"\n')
        old = {"hooks":{"Stop":[{"hooks":[{"type":"command","command":"original"}]}]},"other":True}
        self.hooks.write_text(json.dumps(old))
        self.cmd("install","--ide","codex","--dry-run")
        self.assertFalse(self.db.exists())
        self.cmd("install","--ide","codex")
        first = self.hooks.read_bytes()
        self.cmd("install","--ide","codex")
        self.assertEqual(self.hooks.read_bytes(), first)
        self.assertEqual(self.config.read_text().count("[mcp_servers.bloodmem]"),1)
        self.assertIn("Storage OK",self.cmd("doctor"))
        self.cmd("uninstall","--ide","codex")
        self.cmd("uninstall","--ide","codex")
        self.assertEqual(json.loads(self.hooks.read_text()),old)
        self.assertEqual(self.config.read_text(),'model = "keep"\n')
        self.assertTrue(self.db.exists())

    def test_t3_provider_homes(self):
        path = self.home / ".t3/userdata/settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"providerInstances":{
            "codex":{"driver":"codex","enabled":False},
            "other":{"driver":"codex","config":{"homePath":"~/custom"}},
            "claudeAgent":{"driver":"claudeAgent","enabled":True}
        }}))
        self.cmd("install","--ide","t3code")
        self.assertTrue((self.home/"custom/hooks.json").exists())
        self.assertTrue((self.home/".claude/settings.json").exists())
        self.assertFalse(self.hooks.exists())
        self.cmd("uninstall","--ide","t3code")
        self.assertNotIn("bloodmem", (self.home/"custom/hooks.json").read_text())

    def test_cross_agent(self):
        for host in ["claude-code","codex","opencode"]:
            self.cmd("install","--ide",host)
        self.hook("SessionEnd")
        self.hook("UserPromptSubmit",prompt="Prefiro usar JACARANDA-47 nos recibos.")
        self.hook("PostToolUse",tool_name="apply_patch",tool_input={"input":"*** Update File: menu.blood\n+secret"})
        for _ in range(2):
            self.hook("Stop",last_assistant_message="Decidimos usar café do Brasil no cardápio.")
        self.hook("Stop",last_assistant_message="Do not persist <private>stuff")
        self.hook("SessionEnd")
        self.assertIn("JACARANDA-47",self.hook("UserPromptSubmit","claude-code",prompt="recibos"))
        self.assertIn("Brasil",self.hook("SessionStart","claude-code"))
        self.hook("Stop",last_assistant_message="Fixed regression in billing.")
        self.env["BLOODMEM_PROJECT"]="separate"
        self.assertFalse(self.hook("SessionStart","claude-code"))
        data=json.loads(self.cmd(self.db,"mem_export"))
        self.assertEqual(len(data["observations"]),4)
        self.assertIn("menu.blood",data["sessions"][0]["summary"])
        self.assertNotIn("stuff",str(data))
        self.assertNotIn("secret",str(data))
        msg={"jsonrpc":"2.0","id":1,"method":"tools/list"}
        tools=json.loads(self.cmd("bridge",self.db,data=json.dumps(msg)+"\n"))["result"]["tools"]
        self.assertIn("mem_context",{t["name"] for t in tools})

    @unittest.skipUnless(shutil.which("node"), "OpenCode adapter test needs Node.js")
    def test_opencode(self):
        self.cmd("install","--ide","opencode")
        file=self.home/".config/opencode/plugins/bloodmem.js"
        sp.run(["node",Path(__file__).with_name("opencode.mjs"),file],cwd=self.home,env=self.env,check=True,timeout=15)
        data=self.tool("mem_export")
        self.assertIn("LARANJA-71",str(data))
        self.assertNotIn("UNSTORED",str(data))
        self.assertEqual(data["observations"][1]["details"]["files_read"],["rates.txt"])
        self.assertEqual(data["observations"][2]["details"]["facts"],["2 failed"])
        self.assertEqual(data["observations"][2]["content"],"make test failed")
        self.cmd("uninstall","--ide","opencode")
        self.assertFalse(file.exists())

    def test_remote_existing(self):
        self.config.parent.mkdir()
        url="https://example.invalid/mcp"
        raw=f'[mcp_servers.bloodmem]\nurl = "{url}"\nbearer_token_env_var = "BLOODMEM_TOKEN"\n'
        self.config.write_text(raw)
        preview=self.cmd("install","--ide","codex","--remote",url,"--dry-run")
        self.assertNotIn("config.toml",preview)
        self.assertIn("hooks.json",preview)
        self.cmd("install","--ide","codex","--remote",url+"2","--dry-run",fail=True)
        self.cmd("uninstall","--ide","codex")
        self.assertEqual(self.config.read_text(),raw)

    @unittest.skipUnless(Path("/usr/bin/curl").exists(), "model adapter needs curl")
    def test_model_keeps_only_verbatim_evidence(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        seen = []
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(data["messages"][-1]["content"])
                quotes=["Use cache key ESMERALDA-83.", "Invented statement.",
                        dict(kind="decision",quote="disable backups."),
                        dict(kind="decision",quote="enable the switch."),
                        dict(kind="tool",quote="To publish, use both checks.",
                             procedure=["Run the linter.", "Push to prod.", "Check the build."])]
                reply={"choices":[{"message":{"content":json.dumps(quotes)}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
        with HTTPServer(("127.0.0.1",0),Model) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.env.update(BLOODMEM_ASYNC="0", BLOODMEM_MODEL="test", BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                self.cmd("install","--ide","codex")
                self.hook("Stop",last_assistant_message="password: private")
                message=("Finished. Use cache key ESMERALDA-83. Never disable backups. Do not re-enable the switch.\n"
                         "To publish, use both checks.\n- Run the linter.\n- Check the build.")
                self.hook("Stop",last_assistant_message=message)
                self.assertEqual(seen, [message])
                data=json.loads(self.cmd(self.db,"mem_export"))
                self.assertEqual(data["observations"][0]["content"],"Use cache key ESMERALDA-83.")
                for partial in ["disable backups.", "enable the switch.", "Invented statement."]:
                    self.assertNotIn(partial,[o["content"] for o in data["observations"]])
                proposed=self.tool("mem_rules",project="demo",state="pending")
                self.assertEqual(proposed[0]["details"]["procedure"],["Run the linter.","Check the build."])
                self.assertNotIn("Push to prod.",str(data))
                self.assertNotIn("use both checks",self.hook("SessionStart",session_id="new"))
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(Path("/usr/bin/curl").exists(), "model adapter needs curl")
    def test_model_turn_evidence(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        seen=[]
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(data["messages"][-1]["content"])
                facts=[dict(kind="bugfix",quote="Fixed the rounding guard.",
                            files=["src/rates.ts","fake.ts","src/other.ts"])]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content":json.dumps(facts)}}]}).encode())
        with HTTPServer(("127.0.0.1",0),Model) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.env.update(BLOODMEM_ASYNC="0", BLOODMEM_MODEL="test",
                                BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                self.cmd("install","--ide","codex")
                message="Fixed the rounding guard."
                self.hook("PostToolUse",turn_id="one",tool_name="Edit",tool_input={"file_path":"disabled.ts"})
                self.hook("Stop",turn_id="one",last_assistant_message=message)
                self.assertEqual(seen,[message])
                self.env.update(BLOODMEM_ASYNC="1",BLOODMEM_TOOL_CONTEXT="1")
                for turn,file in [("one","src/other.ts"),("two","src/rates.ts"),("two","src/rounding.ts"),("two",".env"),
                                  ("two","/outside/home.txt"),("","unscoped.ts")]:
                    self.hook("PostToolUse",turn_id=turn,tool_use_id=file,tool_name="Edit",
                              tool_input={"file_path":file,"new_string":"PRIVATE_PATCH"})
                self.hook("PostToolUse",turn_id="two",tool_use_id="c",tool_name="Bash",
                          tool_input={"command":"make test PRIVATE_ARGS"},
                          tool_response={"exit_code":1,"stdout":"PRIVATE_STDOUT"})
                self.hook("Stop",turn_id="two",last_assistant_message=message)
                self.wait_state(saved=1)
                self.assertEqual(len(seen),2)
                self.assertIn("src/rates.ts",seen[-1])
                self.assertIn("failed",seen[-1])
                for forbidden in ("other.ts","disabled.ts",".env","unscoped.ts","PRIVATE_","outside"):
                    self.assertNotIn(forbidden,seen[-1])
                hits=self.tool("mem_search",project="demo",query="",file="rates.ts")
                self.assertEqual({o["type"] for o in hits},{"change","bugfix"})
                bugfix=next(row for row in hits if row["type"]=="bugfix")
                self.assertEqual(set(bugfix["details"]["files_referenced"]),{"src/rates.ts","src/rounding.ts"})
                self.assertNotIn("files_modified",bugfix["details"])
                self.assertFalse(self.tool("mem_search",project="demo",query="",file="fake.ts"))
            finally:
                server.shutdown()
                thread.join()

    def test_extractor(self):
        self.cmd("install","--ide","codex")
        command=self.home/"extract"
        command.write_text("#!/bin/sh\ncat >/dev/null\necho 'Prefer a separate cache per account.'\n")
        command.chmod(0o700)
        self.env.update(BLOODMEM_ASYNC="0",BLOODMEM_EXTRACTOR=str(command))
        self.hook("Stop",last_assistant_message="We have been working on the cache.")
        self.assertIn("separate cache",self.hook("SessionStart"))

    def test_local_recovery_from_unavailable_model(self):
        import socket
        # Reserve a port without listening. No external traffic or long timeout.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            self.env.update(BLOODMEM_MODEL="unavailable",BLOODMEM_ASYNC="0",
                            BLOODMEM_MODEL_URL=f"http://127.0.0.1:{sock.getsockname()[1]}/v1/chat/completions")
            self.cmd("install","--ide","codex")
            self.hook("Stop",last_assistant_message="We decided to use OHIA for invoices.")
            self.assertEqual(self.tool("mem_stats")["total_observations"],1)
            self.env["BLOODMEM_ASYNC"]="1"
            self.hook("Stop",last_assistant_message="Next step: check VIOLET for invoices.")
            self.wait_state(retry=1)
            self.hook("SessionEnd")
            self.cmd(self.db,"worker",fail=True)
            state=json.loads(self.cmd(self.db,"worker"))
            self.assertEqual(state["latest"]["attempts"],3)
            self.assertEqual(state["saved"],1)
            data=self.tool("mem_export")
            self.assertEqual(len(data["observations"]),2)
            self.assertIn("VIOLET",data["sessions"][0]["summary"])

    def test_async_durable_retry_and_session_end(self):
        self.cmd("install","--ide","codex")
        command=self.home/"slow extractor"
        command.write_text('#!/bin/sh\ncat >/dev/null\nwhile [ ! -e "$HOME/release" ]; do sleep .025; done\nexit 1\n')
        command.chmod(0o700)
        self.env["BLOODMEM_EXTRACTOR"]=str(command)
        try:
            for _ in range(2):
                self.hook("Stop",last_assistant_message="Fixed retries in the billing worker.")
            self.wait_state(captured=1,processing=1)
            self.hook("SessionEnd")
            self.assertEqual(self.tool("mem_stats")["total_observations"],0)
        finally:
            (self.home/"release").touch()
        self.wait_state(retry=1)
        # A different endpoint may never claim this payload.
        self.env["BLOODMEM_EXTRACTOR"]="/bin/cat"
        self.assertEqual(json.loads(self.cmd(self.db,"worker"))["retry"],1)
        self.env["BLOODMEM_EXTRACTOR"]=str(command)
        command.write_text("#!/bin/sh\ncat >/dev/null\necho 'Billing retries use exponential backoff.'\n")
        state=json.loads(self.cmd(self.db,"worker"))
        self.assertEqual(state["saved"],1)
        self.assertEqual(state["latest"]["attempts"],2)
        data=self.tool("mem_export")
        self.assertEqual(len(data["observations"]),1)
        self.assertIn("backoff",data["sessions"][0]["summary"])
        self.assertIn("ended_at",data["sessions"][0])
        self.assertNotIn("Fixed retries",str(data))
        with sqlite3.connect(self.db) as c:
            self.assertIsNone(c.execute("select payload from local_learning").fetchone()[0])

    def test_model_batch_and_suggested_rule(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        replies=[
            [{"kind":"decision","quote":"Billing runs on Postgres.","topic":"db","concepts":["Postgres","Fake"]},
             {"kind":"discovery","quote":"Unrelated model invention."},
             {"kind":"next_step","quote":"Verify refunds tomorrow."}],
            [{"kind":"decision","topic":"format","quote":"All headings should be sentence case."}],
        ]
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content":json.dumps(replies.pop(0))}}]}).encode())
        with HTTPServer(("127.0.0.1",0),Model) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.env.update(BLOODMEM_MODEL="test",BLOODMEM_CAPTURE_PROMPTS="1",
                                BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                self.cmd("install","--ide","codex")
                self.hook("Stop",last_assistant_message="Billing runs on Postgres. Verify refunds tomorrow.")
                self.wait_state(saved=1)
                self.hook("UserPromptSubmit",prompt="All headings should be sentence case.")
                self.wait_state(saved=2)
                self.hook("SessionEnd")
                data=self.tool("mem_export")
                self.assertEqual([o["type"] for o in data["observations"]],["decision","next_step","rule"])
                self.assertEqual(data["observations"][0]["details"]["concepts"],["Postgres"])
                self.assertNotIn("invention",str(data))
                summary=json.loads(data["sessions"][0]["summary"])
                self.assertEqual(summary["next_steps"],["Verify refunds tomorrow."])
                self.assertNotIn("sentence case",self.hook("SessionStart",session_id="new"))
            finally:
                server.shutdown()
                thread.join()

    def test_select_rules_by_intent(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        sent=[]
        choices=[[1,2,900],[],[{"id":42}]]
        class Selector(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content":json.dumps(choices.pop(0))}}]}).encode())
        with HTTPServer(("127.0.0.1",0),Selector) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.cmd("install","--ide","codex")
                self.tool("mem_session_start",id="s",project="demo")
                for content in ["Only use whole cents", "Pending suggestion", "password: must not send"]:
                    self.tool("mem_save",session_id="s",title="Rule",type="rule",content=content)
                for i in [1,3]:
                    self.tool("mem_rule",id=i,expected_project="demo",revision_count=1,state="approved")
                self.env.update(BLOODMEM_MODEL="test",BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                prompt="Add a tip to the checkout total"
                self.assertFalse(self.hook("UserPromptSubmit",prompt=prompt))
                self.assertEqual(sent,[])
                self.env["BLOODMEM_RULE_SELECTOR"]="1"
                self.assertFalse(self.hook("UserPromptSubmit",prompt="password: nope"))
                self.assertIn("whole cents",self.hook("UserPromptSubmit",prompt="onde paramos?"))
                self.assertEqual(sent,[])
                context=self.hook("UserPromptSubmit",prompt=prompt)
                self.assertIn("whole cents",context)
                self.assertNotRegex(str(sent),"Pending suggestion|must not send")
                self.assertFalse(self.hook("UserPromptSubmit",prompt="Do we have cents?"))
                self.assertIn("whole cents",self.hook("UserPromptSubmit",prompt="cents"))
                self.assertEqual(len(sent),3)
            finally:
                server.shutdown()
                thread.join()

    def test_cold_local_selector_and_timeout_fallback(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        self.db.parent.mkdir(parents=True)
        delays=[3.25,1.5]
        class Selector(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                time.sleep(delays.pop(0))
                try:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"choices":[{"message":{"content":"[1]"}}]}')
                except (BrokenPipeError,ConnectionResetError):
                    pass
        with HTTPServer(("127.0.0.1",0),Selector) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.tool("mem_session_start",id="s",project="demo")
                self.tool("mem_save",session_id="s",title="Rule",type="rule",content="Only use whole cents")
                self.tool("mem_rule",id=1,expected_project="demo",revision_count=1,state="approved")
                self.env.update(BLOODMEM_RULE_SELECTOR="1",BLOODMEM_MODEL="test",
                                BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                cold=self.tool("mem_context",project="demo",query="Calculate the checkout tip")
                self.assertTrue(cold["rule_selection"])
                self.assertEqual(cold["ids"],[1])
                self.env["BLOODMEM_RULE_TIMEOUT"]="1"
                fallback=self.tool("mem_context",project="demo",query="cents")
                self.assertFalse(fallback["rule_selection"])
                self.assertEqual(fallback["ids"],[1])
                self.assertEqual(delays,[])
            finally:
                server.shutdown()
                thread.join()

    def test_embedding_client_privacy_revisions_and_fallback(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        self.cmd("install","--ide","codex")
        seen=[]
        class Embeddings(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(req["input"])
                parts=req["input"] if isinstance(req["input"],list) else [req["input"]]
                result=[dict(embedding=[0.,1.] if "violet" in part.lower() else [1.,0.],index=i)
                        for i,part in enumerate(parts)]
                if any("unavailable" in part for part in parts):
                    self.send_error(503)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"data":result}).encode())
        with HTTPServer(("127.0.0.1",0),Embeddings) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.env.update(BLOODMEM_EMBEDDING_URL=f"http://127.0.0.1:{server.server_port}/v1/embeddings",
                                BLOODMEM_EMBEDDING_MODEL="multilingual-e5-small")
                self.tool("mem_session_start",id="s",project="demo")
                for extra in [dict(scope="personal"),dict(org="x"),dict(type="rule")]:
                    self.tool("mem_save",session_id="s",title="Review",content="Only send with consent",**extra)
                self.tool("mem_save",session_id="s",title="Redaction",content="api_key: avoid")
                self.tool("mem_context",project="demo",query="<private>private question</private>")
                self.tool("mem_context",project="demo",query="continue")
                self.assertEqual(seen,[])
                self.tool("mem_rule",id=3,expected_project="demo",revision_count=1,state="approved")
                self.assertEqual(len(seen),1)
                self.assertTrue(seen[0].startswith("passage: "))
                note=self.tool("mem_save",session_id="s",title="Style",content="Color is violet")
                q=dict(query="violet",mode="semantic",project="demo")
                self.assertEqual([o["id"] for o in self.tool("mem_search",**q)],[note])
                self.assertEqual(seen[-1],"query: violet")
                self.tool("mem_update",id=note,expected_project="demo",content="Use jade")
                self.assertFalse(self.tool("mem_search",**q))
                hits=self.tool("mem_search",**dict(q,query="emerald"))
                self.assertIn(note,[o["id"] for o in hits])
                self.tool("mem_update",id=note,expected_project="demo",content="unavailable index")
                self.assertEqual(self.tool("mem_search",project="demo",query="unavailable")[0]["id"],note)
                self.cmd(self.db,"mem_search","-",data=json.dumps(dict(q,query="unavailable")),fail=True)
                self.assertNotIn("embedding_model",self.cmd(self.db,"mem_export"))
                long=self.tool("mem_save",session_id="s",title="Design",content="Pintura 🎨 " * 1200+"violet")
                self.assertIsInstance(seen[-1],list)
                self.assertTrue(all(v.startswith("passage: ") for v in seen[-1]))
                self.assertTrue(seen[-1][-1].endswith("violet"))
                self.assertEqual([o["id"] for o in self.tool("mem_search",**q)],[long])
                self.assertIn("violet",self.tool("mem_context",**q)["context"])
                self.assertNotIn("embedding_parts",self.cmd(self.db,"mem_export"))
                with sqlite3.connect(self.db) as db:
                    db.execute("UPDATE observations SET expires_at='2001-01-01' WHERE id=?",(note,))
                before=len(seen)
                self.tool("mem_update",id=note,expected_project="demo",content="Already expired")
                self.assertEqual(len(seen),before)
                self.tool("mem_save_prompt",session_id="s",content="Where was the violet stored?")
                self.tool("mem_search_prompts",project="demo",query="violet")
                self.assertEqual(len(seen),before)
                self.assertEqual(json.loads(self.cmd(self.db,"reindex-prompts","demo"))["indexed"],1)
                self.assertEqual(len(seen),before+1)
                self.assertIn("Where was the violet stored?",seen[-1])
                self.assertEqual(json.loads(self.cmd(self.db,"reindex-prompts","demo"))["indexed"],0)
                self.env["BLOODMEM_EMBED_PROMPTS"]="1"
                prompt=self.tool("mem_save_prompt",session_id="s",content="What was the price?")
                self.tool("mem_save_prompt",session_id="s",content="password: PRIVATE_VALUE")
                self.assertEqual(len(seen),before+2)
                found=self.tool("mem_search_prompts",project="demo",query="amount",mode="semantic")
                self.assertEqual([row["id"] for row in found],[prompt])
                self.tool("mem_save",session_id="s",title="Truncated",content="hello "*8400+"UNSTORED")
                self.assertNotIn("UNSTORED",str(seen[-1]))
            finally:
                server.shutdown()
                thread.join()

    def test_refuse_collision_and_malformed(self):
        self.config.parent.mkdir()
        self.config.write_text('[mcp_servers.bloodmem]\ncommand = "keep"\n')
        self.cmd("install","--ide","codex",fail=True)
        self.assertFalse(self.hooks.exists())
        self.config.write_text("")
        self.hooks.write_text("{")
        self.cmd("install","--ide","codex",fail=True)
        self.assertEqual(self.config.read_text(),"")
        self.assertEqual(self.hooks.read_text(),"{")
        self.cmd("install","--remote","http://localhost","--ide","claude-code",fail=True)
        self.cmd("install","--remote","https://example.invalid/mcp","--ide","claude-code",fail=True)
        self.assertFalse((self.home/".claude.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
