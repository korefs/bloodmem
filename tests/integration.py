"""Black-box checks with the Blood binary alone."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import select
import sqlite3
import subprocess as sp
import tempfile
import unittest

BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"


class Integration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "private.db"

    def call(self, tool, args=None, fail=False, env=None):
        p = sp.run([BIN,self.db,tool,"-"],input=json.dumps(args or {}),cwd=self.root,
                   text=True,capture_output=True,env=env,timeout=12)
        self.assertEqual(p.returncode, int(fail), p.stderr)
        if fail:
            self.assertEqual(p.stdout,"")
            self.assertTrue(p.stderr.strip())
            return p.stderr.strip()
        return json.loads(p.stdout)

    def start(self):
        self.call("mem_session_start",dict(id="session",project="example"))

    def test_stdio(self):
        with sp.Popen([BIN,self.db,"mcp"],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE,bufsize=0) as p:
            def send(message):
                p.stdin.write(message+b"\n")

            def read():
                if not select.select([p.stdout],[],[],5)[0]:
                    p.kill()
                    self.fail("no stdio response")
                return json.loads(p.stdout.readline())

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
            self.assertEqual(len(names),len(tools))
            audit = (BIN.parents[1] / "AUDITORIA.md").read_text()
            documented = re.findall(r"^\| (mem_\w+) \| (?:Implementada|Parcial) \|",audit,re.M)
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
        self.assertEqual(self.db.stat().st_mode & 0o777,0o600)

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
        self.assertEqual(project(),{"project":"team-repo","source":"git_remote"})
        config = self.root/".bloodmem/config.json"
        config.parent.mkdir()
        config.write_text('{"project_name":"From__Config"}')
        self.assertEqual(project()["project"],"from_config")
        env=dict(clean, BLOODMEM_PROJECT="From__Env")
        self.assertEqual(self.call("mem_current_project",env=env)["project"],"from_env")
        self.assertEqual(self.call("mem_current_project",{"project":"explicit"},env=env)["project"],"explicit")
        self.assertFalse(self.db.exists())

    def test_refuse_unrelated_future_and_broken_migration(self):
        with sqlite3.connect(self.db) as c:
            c.executescript("create table personal(text); insert into personal values('preserve');")
        old=self.db.read_bytes()
        self.call("mem_stats",fail=True)
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())
        with sqlite3.connect(self.db) as c:
            c.executescript("create table sessions(id);create table observations(id);create table user_prompts(id);")
        old=self.db.read_bytes()
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())
        with sqlite3.connect(self.db) as c:
            c.execute("pragma user_version=999")
        old=self.db.read_bytes()
        self.call("migrate",fail=True)
        self.assertEqual(old,self.db.read_bytes())

    def test_rollback_after_snapshot(self):
        self.start()
        p=dict(title="original",session_id="session",content="body",topic_key="test/x")
        self.call("mem_save",p)
        with sqlite3.connect(self.db) as c:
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


if __name__=="__main__":
    unittest.main(verbosity=2)
