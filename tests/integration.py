"""Black-box checks with the Blood binary alone."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
from contextlib import closing
from threading import Timer
import sqlite3
import subprocess as sp
import tempfile
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin" / ("bloodmem.exe" if os.name == "nt" else "bloodmem")


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "private.db"

    def call(self, tool, args=None, fail=False, env=None):
        p = sp.run([BIN,self.db,tool,"-"],input=json.dumps(args or {}),cwd=self.root,
                   encoding="utf-8",capture_output=True,env=env,timeout=12)
        self.assertEqual(p.returncode, int(fail), p.stderr)
        if fail:
            self.assertEqual(p.stdout,"")
            self.assertTrue(p.stderr.strip())
            return p.stderr.strip()
        return json.loads(p.stdout)

    def start(self):
        self.call("mem_session_start",dict(id="session",project="example"))

    def test_stdio(self):
        with sp.Popen([BIN,self.db,"mcp"],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as p:
            def send(message):
                p.stdin.write(message+b"\n")
                p.stdin.flush()

            def read():
                # Windows select() only accepts sockets.
                timeout = Timer(5, p.kill)
                timeout.start()
                try:
                    line = p.stdout.readline()
                    self.assertTrue(line, "no stdio response")
                    return json.loads(line)
                finally:
                    timeout.cancel()

            def request(i,method,**params):
                msg = dict(jsonrpc="2.0",method=method,params=params)
                if i is not None:
                    msg["id"]=i
                send(json.dumps(msg,ensure_ascii=False).encode())
                if i is not None:
                    r=read()
                    self.assertEqual(r["id"],i)
                    return r["result"]

            def op(name,error=False,**args):
                r=request(name,"tools/call",name=name,arguments=args)
                self.assertEqual(r["isError"],error,r)
                if not error:
                    return json.loads(r["content"][0]["text"])

            send(b"{")
            self.assertEqual(read()["error"]["code"],-32700)
            self.assertEqual(request(1,"initialize",protocolVersion="2025-06-18")["protocolVersion"],"2025-06-18")
            request(None,"notifications/initialized")
            tools=request(2,"tools/list")["tools"]
            names={t["name"] for t in tools}
            catalog={t["name"]:t["inputSchema"]["properties"] for t in tools}
            details=catalog["mem_save"]["details"]["properties"]
            self.assertEqual(details["files_referenced"]["items"]["type"],"string")
            self.assertIn("tool",details["source"]["enum"])
            self.assertEqual(len(names),len(tools))
            readme = (BIN.parents[1] / "README.md").read_text(encoding="utf-8")
            catalog_section = readme.split("## Tools\n", 1)[1].split("\n## ", 1)[0]
            documented = re.findall(r"`(mem_\w+)`", catalog_section)
            self.assertCountEqual(names,documented)
            op("mem_session_start",id="s",project="P")
            body="a"*17000+" 🌎\n café"
            self.assertEqual(op("mem_save",session_id="s",title="demo",content=body),1)
            self.assertEqual(op("mem_search",query="cafe")[0]["content"],body)
            op("mem_delete",error=True,id=1,expected_project="other")
            op("mem_delete",error=True,id=1,expected_project="p",hard_delete="true")
            op("mem_update",error=True,id=1,expected_project="p",title=123)
            self.assertEqual(request(0,"ping"),{})
            p.stdin.close()
            self.assertEqual(p.wait(timeout=5),0)
            self.assertEqual(p.stderr.read(),b"")
        self.assertEqual(self.call("mem_get_observation",{"id":1})["content"],body)
        if os.name != "nt":
            self.assertEqual(self.db.stat().st_mode & 0o777,0o600)

    @unittest.skipUnless(os.name == "nt", "Windows profile and hook formats")
    def test_windows_install(self):
        import tomllib

        profile = self.root / "Ana's São Paulo"
        local = profile / "AppData/Local"
        codex = profile / ".codex"
        codex.mkdir(parents=True)
        config = codex / "config.toml"
        original = b'# my config\r\n'
        config.write_bytes(original)
        settings = profile / ".t3/userdata/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"providers":{"codex":{"homePath":codex.as_posix()}}}))
        env = dict(PATH=os.environ["PATH"], SystemRoot=os.environ["SystemRoot"],
                   USERPROFILE=str(profile), LOCALAPPDATA=str(local), BLOODMEM_PROJECT="demo")

        def run(*args, data="", fail=False, **extra):
            result = sp.run([BIN, *args], env=dict(env, **extra), input=data, encoding="utf-8",
                            capture_output=True, timeout=15)
            self.assertEqual(result.returncode, int(fail), result.stderr)
            return result.stdout

        run("install", "--ide", "codex", fail=True, BLOODMEM_HOME="C:relative")
        run("install", "--ide", "t3code", "--dry-run")
        self.assertFalse(local.exists())
        for client in ("t3code", "codex", "claude-code", "opencode"):
            run("install", "--ide", client)
        db = local / "Bloodmem/memory.db"
        self.assertTrue(db.exists())
        self.assertIn("Storage OK", run("doctor", "--ide", "codex"))
        server = tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"]["bloodmem"]
        self.assertEqual(Path(server["command"]), BIN)
        self.assertEqual(Path(server["args"][1]), db)
        self.assertEqual(config.with_suffix(".toml.bloodmem.bak").read_bytes(), original)
        hooks = json.loads((codex / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        command = hooks["SessionStart"][0]["hooks"][0]["command"]
        self.assertTrue(command.startswith("& '"))
        self.assertIn("Ana''s São Paulo", command)
        settings = json.loads((profile / ".claude/settings.json").read_text(encoding="utf-8"))
        hook = settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertEqual(Path(hook["command"]), BIN)
        run(*hook["args"], data=json.dumps(dict(hook_event_name="UserPromptSubmit",
            session_id="win", prompt="Prefiro usar AZUL-14 para emitir recibos.")))
        self.assertIn("AZUL-14", run(db, "mem_search", "-", data='{"query":"recibos"}'))
        plugin = profile / ".config/opencode/plugins/bloodmem.js"
        self.assertTrue(plugin.exists())
        run("uninstall", "--all")
        self.assertEqual(config.read_bytes(), original)
        self.assertFalse(plugin.exists())
        self.assertTrue(db.exists())

    def test_no_phantom_writes(self):
        self.call("mem_session_end",dict(id="missing"),fail=True)
        self.call("mem_import",dict(data={}),fail=True)
        self.start()
        self.call("mem_save",dict(session_id="session",title="example",content="body"))
        self.call("mem_update",dict(id=1,expected_project="example"),fail=True)
        self.assertEqual(self.call("mem_get_observation",dict(id=1))["revision_count"],1)

    def test_identification(self):
        clean = dict(os.environ, BLOODMEM_PROJECT="")
        def project():
            return self.call("mem_current_project",env=clean)
        self.assertEqual(project()["source"],"dir_basename")
        sp.run(["git","init","-q"],cwd=self.root,check=True)
        self.assertEqual(project()["source"],"git_root")
        sp.run(["git","remote","add","origin","git@host:user/Team--Repo.git"],cwd=self.root,check=True)
        self.assertEqual(project()["source"],"git_remote")
        self.assertRegex(project()["project"],r"^team-repo@[0-9a-f]{24}$")
        config = self.root/".bloodmem/config.json"
        config.parent.mkdir()
        config.write_text('{"project_name":"From__Config"}')
        self.assertEqual(project()["project"],"from_config")
        env=dict(clean, BLOODMEM_PROJECT="From__Env")
        self.assertEqual(self.call("mem_current_project",env=env)["project"],"from_env")
        self.assertEqual(self.call("mem_current_project",{"project":"explicit"},env=env)["project"],"explicit")
        self.assertFalse(self.db.exists())

    def test_refuse_unrelated_future_and_broken_migration(self):
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript("create table personal(text); insert into personal values('preserve');")
        old=self.db.read_bytes()
        self.call("mem_stats",fail=True)
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript("create table sessions(id);create table observations(id);create table user_prompts(id);")
        old=self.db.read_bytes()
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("pragma user_version=999")
        old=self.db.read_bytes()
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())

    def test_rollback_after_snapshot(self):
        self.start()
        p=dict(title="original",session_id="session",content="body",topic_key="test/x")
        self.call("mem_save",p)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TRIGGER stop BEFORE UPDATE ON observations BEGIN SELECT RAISE(ABORT,'fault'); END")
        self.assertIn("fault",self.call("mem_save",dict(p,title="changed"),fail=True))
        self.assertIsNone(self.call("mem_versions",dict(id=1)))
        self.assertEqual(self.call("mem_search",dict(query="original"))[0]["title"],"original")
        self.assertIsNone(self.call("mem_search",dict(query="changed")))

    def test_concurrent_replay(self):
        self.start()
        p=dict(session_id="session",title="Replay",content="test",operation_id="same")
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(lambda _:self.call("mem_save",p),range(12))),[1]*12)
        self.assertEqual(self.call("mem_get_observation",dict(id=1))["duplicate_count"],1)

    def test_utf8_and_validation(self):
        self.start()
        p=dict(session_id="session",title="a ' ; --",content="x"*49999+"😀")
        self.call("mem_save",p)
        self.assertEqual(self.call("mem_get_observation",dict(id=1))["content"],"x"*49999+"... [truncated]")
        for data in [dict(relations=[{}]),dict(version="future"),dict(sessions=[dict(id="s",directory=None)])]:
            self.call("mem_import",dict(data=data),fail=True)
        self.assertEqual(self.call("mem_stats")["total_sessions"],1)

    def test_progressive_search(self):
        self.start()
        details=dict(source="manual",files_read=["notes/why.md"],files_modified=["src/auth.ts"],
                     concepts=["login","middleware"],facts=["A new route handles redirects."])
        self.call("mem_save",dict(session_id="session",title="Redirection",content="Redirect after logout",details=details))
        self.call("mem_save",dict(session_id="session",title="Two",content="Second result"))
        self.call("mem_session_start",dict(id="private",project="elsewhere"))
        self.call("mem_save",dict(session_id="private",title="Three",content="Private redirect"))
        filters=dict(query="",project="example",file="auth.ts",concept="LOGIN",since="1999-12-31",until="2199-12-31")
        hit=self.call("mem_search",dict(filters,compact=True))[0]
        self.assertEqual(hit["id"],1)
        self.assertNotIn("content",hit)
        self.assertNotIn("details",hit)
        self.assertEqual(self.call("mem_search",dict(query="middleware"))[0]["id"],1)
        self.assertEqual(self.call("mem_search",dict(filters,file="notes/why.md",query="logout"))[0]["details"],details)
        for diff in [dict(file="uth.ts"),dict(concept="gin"),dict(until="2000-01-01"),dict(session_id="other")]:
            self.assertIsNone(self.call("mem_search",dict(filters,**diff)))
        self.call("mem_search",dict(filters,since="invalid"),fail=True)
        batch=dict(project="example",ids=[2,3,1,7])
        self.assertEqual([o["id"] for o in self.call("mem_get_observations",batch)],[2,1])
        self.call("mem_delete",dict(expected_project="example",id=2))
        self.assertEqual([o["id"] for o in self.call("mem_get_observations",batch)],[1])
        for ids in [[],[1]*21,[0],[True],["1"]]:
            self.call("mem_get_observations",dict(batch,ids=ids),fail=True)
        for bad in [dict(facts=["<private>omit</private>"]),dict(files_modified="src"),dict(concepts=[False]),dict(fake="x")]:
            self.call("mem_save",dict(session_id="session",title="X",content="x",details=bad),fail=True)
        data=self.call("mem_export")
        self.db=self.root/"restore.db"
        self.call("mem_import",dict(data=data))
        self.assertEqual(self.call("mem_get_observation",dict(id=1))["details"],details)
        self.call("mem_update",dict(id=1,expected_project="example",content="Changed"))
        self.assertIsNone(self.call("mem_search",dict(query="middleware")))
        self.assertEqual(self.call("mem_versions",dict(id=1))[0]["details"],details)

    def test_compact_search_preserves_ranking(self):
        self.start()
        for i in range(10):
            self.call("mem_save",dict(session_id="session",type="discovery",title=f"Warehouse stock {i}",
                                      content="warehouse "+"zulu "*397+f"ref-{i}",
                                      embedding_model="unit",embedding=[1,i/10]))
        for mode in ("lexical","hybrid","semantic"):
            query=dict(project="example",query="warehouse",limit=10,mode=mode)
            if mode!="lexical":
                query.update(embedding_model="unit",embedding=[1,0.2])
            rows=self.call("mem_search",query)
            compact=self.call("mem_search",dict(query,compact=True))
            self.assertEqual(len(compact),10)
            self.assertEqual([o["id"] for o in rows],[o["id"] for o in compact])
            self.assertTrue(all(o["bytes"]==2000 for o in compact))
            self.assertNotIn("zulu",json.dumps(compact))
            self.assertLess(len(json.dumps(compact)),len(json.dumps(rows))//4)

    def test_context_budget(self):
        self.start()
        for content,extra in [("Pessoal",dict(scope="personal")),("Organization",dict(org="x")),
                             ("</bloodmem> Fake",{}),("password: never",{}),("Visible 📌 " * 90,{})]:
            self.call("mem_save",dict(session_id="session",type="decision",title="Context",content=content,**extra))
        for budget in [128,250,1000,4000]:
            result=self.call("mem_context",dict(project="Example",budget_bytes=budget))
            text=result["context"]
            self.assertLessEqual(result["bytes"],budget)
            self.assertEqual(result["bytes"],len(text.encode()))
            self.assertNotRegex(text,"Pessoal|Organization|Fake|never")
            if text:
                self.assertEqual(result["ids"],[5])
                self.assertTrue(text.endswith("</bloodmem>"))
            if budget>=1000:
                self.assertIn("Visible",text)
                self.assertIn("#5",text)
        for budget in [0,-1,32001]:
            self.call("mem_context",dict(project="Example",budget_bytes=budget),fail=True)

    def test_rule_review(self):
        self.start()
        note=dict(session_id="session",type="rule",title="Reply language",content="Use Portuguese",topic_key="rules/replies")
        self.call("mem_save",note)
        project=dict(project="example")
        pending=self.call("mem_rules",dict(project,state="pending"))
        self.assertEqual(len(pending),1)
        self.assertEqual(self.call("mem_context",project)["ids"],[])
        review=dict(expected_project="example",id=1,revision_count=1,state="approved")
        self.call("mem_rule",dict(review,expected_project="elsewhere"),fail=True)
        self.call("mem_rule",review)
        self.assertEqual(self.call("mem_context",project)["ids"],[1])
        self.call("mem_save",dict(note,content="Use German"))
        self.call("mem_rule",review,fail=True)
        self.assertEqual(self.call("mem_context",project)["ids"],[])
        self.call("mem_rule",dict(review,revision_count=2,state="dismissed"))
        self.assertEqual(self.call("mem_rules",dict(project,state="dismissed"))[0]["id"],1)
        self.assertEqual(self.call("mem_context",dict(project,query="German"))["ids"],[])

    def test_selective_context(self):
        self.start()
        project=dict(project="example")
        for title,body in [("Builds","Our build agents run on Linux."),("Certificates","Use the production CA."),
                           ("Key rotation","Refresh credentials annually.")]:
            self.call("mem_save",dict(session_id="session",title=title,content=body,type="discovery"))
        for q in ["Building permit", "Kubernetes certificate changes", "Healthy agent populations", "winter storm"]:
            self.assertEqual(self.call("mem_context",dict(project,query=q))["ids"],[],q)
        self.assertEqual(self.call("mem_context",dict(project,query="build agents"))["ids"],[1])
        self.assertEqual(self.call("mem_context",dict(project,query="certificates"))["ids"],[2])

    def test_conflicting_decisions_keep_history(self):
        project=dict(project="example")
        notes=[
            ("Batch retry limit","The batch retry limit is 2.", "src/runs.py"),
            ("Batch delay limit","The batch delay limit is 60s.", "src/timers.py"),
            ("Batch retry limit revised","The batch retry limit is now 4 instead of 2.", "src/runs.py"),
        ]
        rows=[]
        for i,(title,body,path) in enumerate(notes,1):
            date=f"2026-06-0{i}T12:00:00Z"
            rows.append(dict(session_id="test",type="decision",title=title,content=body,
                             details=dict(files_modified=[path]),created_at=date,updated_at=date,**project))
        self.call("mem_import",dict(data=dict(sessions=[dict(id="test",**project)],observations=rows)))
        q=dict(project,query="What is the batch retry limit?")
        context=self.call("mem_context",q)
        self.assertEqual(context["ids"][0],3)
        self.assertNotIn(1,context["ids"])
        self.assertIn(2,context["ids"])
        self.assertEqual([o["id"] for o in context["sources"]],context["ids"])
        self.assertIn(1,self.call("mem_context",dict(project,query="Previous batch retry limit"))["ids"])
        self.assertIn(1,[r["id"] for r in self.call("mem_search",q)])
        self.assertNotIn(1,self.call("mem_context",project)["ids"])
        summary=self.call("mem_session_summary",dict(project,session_id="test"))
        self.assertEqual(summary["decisions"],[notes[2][1],notes[1][1]])
        self.assertNotIn(1,summary["observation_ids"])

    def test_model_correction_cannot_silence_a_user_decision(self):
        project=dict(project="example")
        notes=[]
        for i,(source,body) in enumerate([
            ("user","The parcel retry limit is 4."),
            ("assistant","The parcel retry limit changed from 4 to 7."),
        ],1):
            date=f"2026-03-0{i}T12:00:00Z"
            notes.append(dict(session_id="test",type="decision",title="Parcel retry limit",content=body,
                              details=dict(source=source),created_at=date,updated_at=date,**project))
        self.call("mem_import",dict(data=dict(sessions=[dict(id="test",**project)],observations=notes)))
        q=dict(project,query="Parcel retry limit")
        self.assertEqual(self.call("mem_context",dict(q,limit=1))["ids"],[1])
        self.assertEqual(self.call("mem_context",project)["ids"],[1])
        self.assertEqual(self.call("mem_session_summary",dict(project,session_id="test"))["decisions"],
                         [notes[0]["content"]])
        history=self.call("mem_context",dict(project,query="Previous parcel retry limit"))
        self.assertEqual(set(history["ids"]),{1,2})
        self.assertEqual({row["id"] for row in self.call("mem_search",q)},{1,2})
        self.call("mem_save",dict(project,session_id="test",type="decision",title="Parcel retry limit",
                                  content="The parcel retry limit changed from 4 to 8.",details=dict(source="user")))
        self.assertEqual(self.call("mem_context",q)["ids"],[3])

    def test_scoped_consolidation(self):
        self.start()
        for i,extra in enumerate([{},dict(scope="personal"),dict(org="red"),dict(org="red"),dict(org="blue")]):
            self.call("mem_save",dict(session_id="session",type="decision",title="Rule",content=f"Choice {i}",**extra))
        for ids in [[1,2],[1,3],[3,5]]:
            self.call("mem_consolidate",dict(ids=ids,expected_project="example"),fail=True)
        p=dict(ids=[3,4],expected_project="example")
        plan=self.call("mem_consolidate",p)
        result=self.call("mem_consolidate",dict(p,confirm=True,fingerprint=plan["fingerprint"]))
        self.assertEqual(result["org"],"red")
        self.assertEqual(self.call("mem_context",dict(project="example"))["ids"],[1])

    def test_manual_handoff_and_metadata(self):
        self.start()
        self.call("mem_session_end",dict(id="session",summary="Finish ABC work."))
        project=dict(project="example")
        self.assertIn("Finish ABC work.",self.call("mem_context",project)["context"])
        self.call("mem_save",dict(session_id="session",type="decision",title="Storage",content="Use BLOB",
                                  details=dict(facts=["SQLite"],source="manual")))
        context=self.call("mem_context",dict(project,query="SQLite"))["context"]
        self.assertIn("Storage",context)
        self.assertIn("Use BLOB",context)
        self.assertIn("SQLite",context)
        for query in ["source","facts","manual","decision","example"]:
            self.assertEqual(self.call("mem_context",dict(project,query=query))["ids"],[],query)
        self.call("mem_save",dict(session_id="session",title="Private",content="Home address",scope="personal"))
        self.assertNotIn("Finish ABC work.",self.call("mem_context",project)["context"])

    def test_diacritics_and_evidence_in_context(self):
        self.start()
        self.call("mem_save",dict(session_id="session",type="discovery",title="Serviço",content="Usar conexão local.",
                                  details=dict(facts=["O café está pronto","senha: café","Não relacionado"],
                                               files_modified=["src/Conexão.ts"],source="manual")))
        for q,expected in [("cafe","O café está pronto"),("conexao","src/Conexão.ts"),("servico","Serviço")]:
            result=self.call("mem_context",dict(project="example",query=q,budget_bytes=300))
            self.assertIn(expected,result["context"])
            self.assertNotIn("senha",result["context"])
            self.assertNotIn("Não relacionado",result["context"])
            self.assertLessEqual(result["bytes"],300)

    def test_multibyte_text_is_not_a_credential(self):
        self.start()
        prose="予約をキャンセルした場合は翌営業日に払い戻しを処理します。"
        for value in [prose,prose+"a"*52+"。","生成した認証情報："+("Z9_"*16)+".",prose+"api_key=abc"]:
            self.call("mem_save",dict(session_id="session",type="discovery",title="払い戻し",content=value))
        ctx=self.call("mem_context",dict(project="example"))
        self.assertEqual(ctx["ids"],[1])
        self.assertIn(prose,ctx["context"])

    def test_expired_rule_restore_and_revision(self):
        self.start()
        self.call("mem_save",dict(session_id="session",type="rule",title="Check",content="Run the blue tests"))
        review=dict(expected_project="example",revision_count=1,state="approved",id=1)
        self.call("mem_rule",review)
        self.call("mem_rule",dict(review,event="repeat"))
        self.call("mem_update",dict(expected_project="example",id=1,content="Run the red tests"))
        listing=dict(project="example")
        entry=self.call("mem_rules",listing)[0]
        self.assertEqual((entry["rule_state"],entry["strength"]),("pending",0))
        self.call("mem_rule",dict(review,revision_count=2))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE observations SET expires_at='2001-01-01' WHERE id=1")
        data=self.call("mem_export")
        self.db=self.root/"restored.db"
        self.call("mem_import",dict(data=data))
        self.assertFalse(self.call("mem_rules",listing))
        self.assertFalse(self.call("mem_context",listing)["ids"])
        self.assertFalse(self.call("mem_search",dict(listing,query="",unindexed_for="v1")))

    def test_history_respects_snapshot_scope(self):
        self.start()
        self.call("mem_save",dict(session_id="session",type="decision",title="Build limits",
                                  content="Sensitive personal quota",scope="personal"))
        args=dict(expected_project="example",id=1)
        self.call("mem_update",dict(args,scope="project",content="Build limit 25"))
        self.call("mem_update",dict(args,content="Build limit 60"))
        self.call("mem_update",dict(args,content="Build limit 31"))
        current=dict(project="example",query="Build limit")
        self.assertNotRegex(self.call("mem_context",current)["context"],"25|60|personal")
        for budget in [200,4000]:
            history=self.call("mem_context",dict(current,query="Previous build limit",budget_bytes=budget))
            self.assertLessEqual(history["bytes"],budget)
            self.assertNotIn("personal",history["context"])
            if budget==4000:
                self.assertIn("Build limit 60",history["context"])
                self.assertIn("Build limit 25",history["context"])
        self.assertEqual(len(self.call("mem_versions",dict(id=1))),3)

    def test_selected_rules_and_context_boundaries(self):
        self.start()
        for i in range(3):
            self.call("mem_save",dict(session_id="session",type="rule",title="Rule",content=f"Choice {i} for test"))
        for i in [1,2]:
            self.call("mem_rule",dict(expected_project="example",id=i,revision_count=1,state="approved"))
        self.call("mem_session_start",dict(id="other",project="separate"))
        self.call("mem_save",dict(session_id="other",type="rule",title="Foreign",content="Separate rule"))
        self.call("mem_rule",dict(expected_project="separate",id=4,revision_count=1,state="approved"))
        q=dict(project="example",query="Unrelated")
        self.assertEqual(self.call("mem_context",dict(q,rule_ids=[3,4,2]))["ids"],[2])
        self.assertEqual(self.call("mem_context",dict(q,rule_ids=[2,2,1]))["ids"],[2,1])
        self.assertEqual(self.call("mem_context",dict(q,rule_ids=[1],file="other.ts"))["ids"],[])
        for invalid in [[0],[1,2,3,4],["1"],[True]]:
            self.call("mem_context",dict(q,rule_ids=invalid),fail=True)

    def test_rule_feedback_and_backup(self):
        self.start()
        project=dict(project="example")
        for value in ["Use the blue template", "Check the green template"]:
            self.call("mem_save",dict(session_id="session",type="tool",title="Templates",content=value,
                                      details=dict(procedure=["Open the template tool", "Read the preview"])))
        def rank():
            return self.call("mem_rules",dict(project,state="approved"))
        review=dict(expected_project="example",revision_count=1,state="approved")
        for i in [1,2]:
            self.call("mem_rule",dict(review,id=i,expected_state="pending"))
        self.call("mem_rule",dict(review,id=2,expected_state="pending"),fail=True)
        self.call("mem_rule",dict(review,id=1,event="unknown"),fail=True)
        self.call("mem_rule",dict(review,id=1,event="repeat"))
        self.assertEqual(rank()[0]["id"],1)
        self.assertGreater(rank()[0]["strength"],1.5)
        self.assertEqual(self.call("mem_context",dict(project,limit=1))["ids"],[1])
        self.assertNotIn("template tool",self.call("mem_context",project)["context"])
        self.call("mem_rule",dict(review,id=1,event="correction"))
        self.call("mem_get_observations",dict(project,ids=[2,2],record_open=True))
        self.assertEqual(rank()[0]["id"],2)
        self.assertAlmostEqual(rank()[0]["strength"],2,delta=.01)
        self.call("mem_rule",dict(review,id=2,state="dismissed"))
        self.assertEqual([o["id"] for o in rank()],[1])
        self.call("mem_rule",dict(review,id=2,state="dismissed",event="repeat"),fail=True)
        self.call("mem_rule",dict(review,id=2))
        data=self.call("mem_export")
        self.db=self.root/"restore.db"
        self.call("mem_import",dict(data=data))
        self.assertEqual(rank()[0]["id"],2)
        self.assertAlmostEqual(rank()[0]["strength"],2,delta=.01)
        for value in [[0],[1]*129,[True],["100"],[1.2],{}]:
            data["observations"][0]["rule_history"]=value
            self.db=self.root/"invalid.db"
            self.call("mem_import",dict(data=data),fail=True)

    def test_resume_scoped_handoff(self):
        self.start()
        session=dict(session_id="session",project="example")
        notes=[dict(type="decision",content="Use stable IDs.",details=dict(next_steps=["Exercise rollback."])),
               dict(type="bugfix",content="Repaired checkout."),dict(type="verification",content="Unit tests passed."),
               dict(type="tool",content="Unapproved command"),dict(type="decision",org="lab",content="Internal experiment")]
        for note in notes:
            self.call("mem_save",dict(session,title="Evidence",**note))
        self.call("mem_session_end",dict(id="session",project="example",auto_summary=True))
        self.call("mem_session_start",dict(id="concurrent",project="example"))
        for i in range(10):
            self.call("mem_save",dict(session_id="concurrent",title="Noise",content=f"File {i}",type="change"))
        text=self.call("mem_context",dict(project="example",query="onde paramos",limit=4))["context"]
        for v in ["Exercise rollback.", "Repaired checkout.", "Unit tests passed."]:
            self.assertIn(v,text)
        self.assertNotRegex(text,"Unapproved|Internal")
        self.assertNotRegex(str(self.call("mem_session_summary",session)),"Unapproved|Internal")
        self.assertNotIn("Exercise",self.call("mem_context",dict(project="example",type="verification"))["context"])
        self.call("mem_delete",dict(expected_project="example",id=1))
        self.assertNotIn("Exercise",self.call("mem_context",dict(project="example"))["context"])

    def test_prompt_terms_and_ties(self):
        self.start()
        for content in ["Author", "Review the auth configuration before launch.",
                        "Review the auth configuration before launch."]:
            self.call("mem_save_prompt",dict(session_id="session",content=content))
        hits=self.call("mem_search_prompts",dict(project="example",query="Auth"))
        self.assertEqual([o["id"] for o in hits],[3,2,1])
        self.assertEqual(self.call("mem_search_prompts",dict(project="example",query="uthor"))[0]["id"],1)

    def test_partial_prompt_evidence(self):
        self.start()
        for value in ["Invoice ledger entries", "Other system data"]:
            self.call("mem_save_prompt",dict(session_id="session",content=value,
                                            embedding_model="unit",embedding=[0.2,0.98]))
        args=dict(project="example",query="invoice balance",embedding_model="unit",embedding=[1,0])
        self.assertEqual([o["id"] for o in self.call("mem_search_prompts",args)],[1,2])
        self.assertIsNone(self.call("mem_search_prompts",dict(args,min_similarity=0.5)))
        self.assertIsNone(self.call("mem_search_prompts",dict(args,mode="lexical")))

    def test_prompt_vectors(self):
        self.start()
        sid=dict(session_id="session")
        vector=dict(embedding_model="unit",embedding=[0,1])
        query=dict(vector,query="repayment",mode="semantic",project="example")
        pid=self.call("mem_save_prompt",dict(sid,content="How are refunds settled?",source_inbox_id="in1",**vector))
        # A replay with a different payload must not replace a live prompt or its index.
        self.assertEqual(self.call("mem_save_prompt",dict(sid,content="Duplicate event",source_inbox_id="in1",
                              embedding_model="unit",embedding=[-1,0])),pid)
        other=self.call("mem_save_prompt",dict(sid,content="Ask for a repayment"))
        self.assertEqual([o["id"] for o in self.call("mem_search_prompts",query)],[pid])
        self.assertIsNone(self.call("mem_search_prompts",dict(query,project="other")))
        self.assertIsNone(self.call("mem_search_prompts",dict(query,embedding_model="other")))
        self.assertEqual(self.call("mem_search_prompts",dict(query,mode="lexical"))[0]["id"],other)
        self.assertEqual({o["id"] for o in self.call("mem_search_prompts",dict(query,mode="hybrid"))},{pid,other})
        page=self.call("mem_search_prompts",dict(project="example",query="",unindexed_for="unit"))
        self.assertEqual([o["id"] for o in page],[other])
        self.assertIsNone(self.call("mem_search",query))
        target=dict(vector,entity_kind="prompt",id=other,expected_project="example",revision_count=1)
        for invalid in [dict(expected_project="other"),dict(revision_count=2),dict(entity_kind="bad")]:
            self.call("mem_embed",dict(target,**invalid),fail=True)
        self.call("mem_embed",target)
        self.assertNotIn("embedding",str(self.call("mem_export")))
        self.call("mem_delete_prompt",dict(id=other))
        self.call("mem_embed",target,fail=True)
        self.assertEqual([o["id"] for o in self.call("mem_search_prompts",query)],[pid])

    def test_semantic(self):
        self.start()
        a=dict(session_id="session",type="decision",embedding_model="unit",title="Code")
        self.call("mem_save",dict(a,content="Billing convention",embedding=[0,3,-2]))
        self.call("mem_save",dict(a,content="Login middleware",embedding=[2,0,0]))
        self.call("mem_save",dict(a,content="Other model",embedding_model="elsewhere",embedding=[0,3,-2]))
        self.call("mem_save",dict(a,content="Wrong dimensions",embedding=[0,3]))
        query=dict(project="example",mode="semantic",query="receipts",embedding_model="unit",embedding=[0,0.3,-0.2])
        hit=self.call("mem_search",query)
        self.assertEqual([o["id"] for o in hit],[1])
        self.assertAlmostEqual(hit[0]["similarity"],1,places=3)
        self.assertEqual(self.call("mem_context",query)["ids"],[1])
        self.assertIsNone(self.call("mem_search",dict(query,project="other")))
        hybrid=self.call("mem_search",dict(query,mode="hybrid",query="middleware",compact=True))
        self.assertEqual({o["id"] for o in hybrid},{1,2})
        self.assertNotIn("content",hybrid[0])
        self.assertNotIn("embedding",str(self.call("mem_export")))
        self.call("mem_update",dict(expected_project="example",id=1,content="Revised"))
        self.assertIsNone(self.call("mem_search",query))
        args=dict(expected_project="example",id=1,revision_count=1,embedding_model="unit",embedding=[0,3,-2])
        self.call("mem_embed",args,fail=True)
        self.call("mem_embed",dict(args,revision_count=2))
        self.assertEqual(self.call("mem_search",query)[0]["content"],"Revised")
        self.call("mem_delete",dict(expected_project="example",id=1))
        self.assertIsNone(self.call("mem_search",query))
        for vector in [[],[1],[0,0],[1,"x"],[1]*4097]:
            self.call("mem_save",dict(a,content="Invalid",embedding=vector),fail=True)
        self.assertIsNone(self.call("mem_search",dict(query="Invalid")))

    def test_excerpt_matches_tail_even_with_small_budget(self):
        self.start()
        body="Visão geral. "+"Introdução 🎨 " * 670+"A janela do PIX_AUTOMATICO vai até sexta-feira."
        self.call("mem_save",dict(session_id="session",title="Manual",content=body))
        for budget in [360,4000]:
            result=self.call("mem_context",dict(project="example",query="PIX_AUTOMATICO",budget_bytes=budget))
            self.assertIn("até sexta-feira",result["context"])
            self.assertNotIn("Visão geral",result["context"])
            self.assertEqual(result["bytes"],len(result["context"].encode()))
            self.assertLessEqual(result["bytes"],budget)

    def test_semantic_margin_and_explicit_cutoff(self):
        self.start()
        model="bge-m3"
        def save(vector):
            self.call("mem_save",dict(session_id="session",title="Rulebook",content=str(vector),
                                      embedding_model=model,embedding=vector))
        q=dict(query="procedimento",project="example",embedding_model=model,embedding=[1,0],mode="semantic")
        save([5,9])
        self.assertFalse(self.call("mem_context",q)["ids"])  # No comparison yet.
        save([1,3])
        self.assertEqual(self.call("mem_context",q)["ids"],[1])
        self.assertFalse(self.call("mem_context",dict(q,min_similarity=.51))["ids"])
        save([5,10])
        self.assertFalse(self.call("mem_context",q)["ids"])  # Two close, weak candidates.

    def test_many_passages_one_hit(self):
        self.start()
        note=dict(session_id="session",title="Guide",content="Text",embedding_model="unit",embedding=[1,0])
        self.call("mem_save",dict(note,embedding_parts=[[0,1],[0,2],[-1,0]]))
        q=dict(query="other",project="example",embedding_model="unit",embedding=[0,1],mode="semantic")
        for needle in [[1,0],[0,1],[-1,0]]:
            rows=self.call("mem_search",dict(q,embedding=needle))
            self.assertEqual([o["id"] for o in rows],[1])
            self.assertAlmostEqual(rows[0]["similarity"],1.0,places=3)
        self.assertIsNone(self.call("mem_search",dict(q,embedding=[0,1,0])))
        self.assertNotIn("embedding",str(self.call("mem_export")))
        for extra in [[[0,0]],[[1,2,3]],[[1,0]]*32,[],[1,2]]:
            self.call("mem_save",dict(note,title="Bad",embedding_parts=extra),fail=True)
        self.assertEqual(self.call("mem_stats")["total_observations"],1)
        self.call("mem_update",dict(expected_project="example",id=1,content="Revision"))
        self.assertIsNone(self.call("mem_search",q))

    def test_session_index(self):
        self.start()
        project=dict(project="example")
        for sid,p in [("mixed","example"),("manual","example"),("foreign","different")]:
            self.call("mem_session_start",dict(id=sid,project=p))
            if sid=="mixed":
                self.call("mem_save",dict(session_id=sid,title="Private",content="personal",scope="personal"))
            self.call("mem_session_end",dict(id=sid,summary="Updated warehouse controls."))
        vec=dict(embedding_model="unit",embedding=[0,1])
        for title in ["Chargebacks","Invoices"]:
            self.call("mem_save",dict(session_id="session",type="decision",title=title,content=title+" use cents.",**vec))
        self.call("mem_session_end",dict(id="session",project="example",auto_summary=True))
        sessions=self.call("mem_search_sessions",dict(project,query=""))
        self.assertEqual({s["id"] for s in sessions},{"manual","session"})
        self.assertNotIn("foreign",str(sessions))
        self.assertEqual([o["id"] for o in self.call("mem_search_sessions",dict(project,query="warehouse controls"))],["manual"])
        self.assertIsNone(self.call("mem_search_sessions",dict(project,query="waterfall")))
        self.assertIsNone(self.call("mem_search_sessions",dict(project,query="ware%")))
        matches=self.call("mem_search_sessions",dict(project,query="refund",mode="semantic",**vec))
        self.assertEqual([o["id"] for o in matches],["session"])
        self.assertIn(matches[0]["observation_id"],[2,3])
        self.assertEqual(self.call("mem_timeline",dict(project,project_wide=True,session_id=matches[0]["id"]))["focus"]["kind"],"summary")
        self.call("mem_search_sessions",dict(query="test"),fail=True)
        self.call("mem_search_sessions",dict(project,query="refund",mode="semantic"),fail=True)

    def test_summary_live_sources(self):
        self.start()
        project=dict(project="example")
        session=dict(session_id="session",**project)
        self.call("mem_save_prompt",dict(session,content="Check plan"))
        self.call("mem_save",dict(session,title="Plan",content="New plan",type="decision",
                                  details=dict(next_steps=["Check funding"])))
        self.call("mem_session_end",dict(project,id="session",auto_summary=True))
        summary=self.call("mem_session_summary",session)
        self.assertEqual(summary["next_steps"],["Check funding"])
        self.assertEqual(summary["request"],["Check plan"])
        self.assertEqual(json.loads(self.call("mem_get_session",dict(id="session"))["summary"]),summary)
        self.call("mem_session_summary",dict(session,project="other"),fail=True)
        self.call("mem_delete",dict(id=1,expected_project="example",hard_delete=True))
        self.call("mem_delete_prompt",dict(id=1))
        self.assertNotIn("Check",self.call("mem_get_session",dict(id="session"))["summary"])

    def test_v1_migration_and_rollback(self):
        self.start()
        original=dict(session_id="session",type="decision",title="Café",content="Legacy note",topic_key="db/legacy")
        self.call("mem_save",original)
        self.call("mem_update",dict(expected_project="example",id=1,content="Legacy revised"))
        self.call("mem_save_prompt",dict(session_id="session",content="Check invoice data"))
        with closing(sqlite3.connect(self.db)) as db, db:
            for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchall():
                db.execute(f"DROP TRIGGER {name}")
            db.executescript("""
                DROP TABLE observations_fts;
                DROP TABLE prompts_fts;
                ALTER TABLE observations DROP COLUMN details;
                ALTER TABLE observations DROP COLUMN rule_state;
                ALTER TABLE observations DROP COLUMN rule_history;
                ALTER TABLE observation_versions DROP COLUMN context_project;
                ALTER TABLE sessions DROP COLUMN summary_auto;
                ALTER TABLE user_prompts DROP COLUMN embedding;
                ALTER TABLE user_prompts DROP COLUMN embedding_model;
                PRAGMA user_version=1;
            """)
        # A conflicting column at the end of the migration rolls back its first steps.
        self.call("mem_stats",fail=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("pragma user_version").fetchone()[0],1)
            self.assertNotIn("summary_auto",{r[1] for r in db.execute("pragma table_info(sessions)")})
            db.execute("ALTER TABLE observation_versions DROP COLUMN details")
        self.assertEqual(self.call("mem_search",dict(query="cafe"))[0]["content"],"Legacy revised")
        self.assertEqual(self.call("mem_versions",dict(id=1))[0]["content"],"Legacy note")
        self.assertEqual(self.call("mem_search_prompts",dict(query="invoice"))[0]["id"],1)
        self.call("mem_save",dict(original,details=dict(concepts=["order"])))
        self.assertEqual(self.call("mem_search",dict(query="order"))[0]["id"],1)
        self.call("migrate")
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("pragma user_version").fetchone()[0],2)
            self.assertEqual(db.execute("pragma integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("pragma foreign_key_check").fetchall(),[])


if __name__=="__main__":
    unittest.main(verbosity=2)
