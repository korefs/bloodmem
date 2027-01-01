"""Compare Bloodmem CLI and MCP responses and persisted data in isolated databases."""
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess as sp
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin/bloodmem"
TABLES = ["sessions", "observations", "user_prompts", "observation_versions",
          "observation_save_operations", "prompt_tombstones", "sync_delete_tombstones",
          "review_clear_events", "capture_project_provenance"]


def run(cmd, params):
    p = sp.run(cmd, input=json.dumps(params)+"\n", text=True, capture_output=True, timeout=15)
    if p.returncode == 1:
        return {"error": p.stderr.strip()}
    if p.returncode or p.stderr:
        raise AssertionError((cmd, p.returncode, p.stderr))
    return json.loads(p.stdout)


def snapshot(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        return {t: [dict(row) for row in db.execute(f"select * from {t} order by rowid")]
                for t in TABLES}


class Consistency(unittest.TestCase):
    maxDiff = 2200

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.mcp_db = self.root / "mcp.db"
        self.db = self.root / "blood.db"
        self.ids = {}

    def compare(self, x, y, field=""):
        if isinstance(x, dict):
            self.assertIsInstance(y, dict)
            self.assertEqual(x.keys(), y.keys(), (x, y))
            for k in x:
                self.compare(x[k], y[k], k)
        elif isinstance(x, list):
            self.assertIsInstance(y, list)
            self.assertEqual(len(x), len(y), (x, y))
            for a, b in zip(x, y):
                self.compare(a, b, field)
        elif x == y:
            self.assertIs(type(x), type(y), field)
        elif x and y and (field.endswith("_at") or field == "review_after"):
            # Only wall clock fields. Fixed imported dates must remain exact.
            self.assertIn(dt.datetime.fromisoformat(x).year, (dt.date.today().year, dt.date.today().year+1), field)
            self.assertLess(abs((dt.datetime.fromisoformat(x) - dt.datetime.fromisoformat(y)).total_seconds()), 5, field)
        elif field in ("sync_id", "entity_key", "superseded_by_sync_id", "event_key") and x and y:
            self.assertNotIn(x, ("obs-0000000000000001","obs-0000000000000002"))
            width = len(x.rsplit("-",1)[-1])
            self.assertIn(width, (16,32))
            self.assertRegex(x, r"^(obs|prompt|review-clear)-[0-9a-f]+$")
            self.assertRegex(y, "^"+x[:-width]+f"[0-9a-f]{{{width}}}$")
            self.assertEqual(self.ids.setdefault(x,y), y)
            self.assertEqual(len(set(self.ids.values())), len(self.ids))
        else:
            self.assertEqual(x, y, field)

    def both(self, op, **args):
        if op == "migrate":  # CLI-only maintenance operation
            x = run([BIN,self.mcp_db,op,"-"],args)
            if isinstance(x, dict):
                self.assertNotIn("error", x)
        else:
            request = dict(jsonrpc="2.0", id=1, method="tools/call",
                           params=dict(name=op, arguments=args))
            result = run([BIN,self.mcp_db,"mcp"],request)["result"]
            text = result["content"][0]["text"]
            x = {"error": text} if result["isError"] else json.loads(text)
        y = run([BIN,self.db,op,"-"],args)
        with self.subTest(operation=op, params=str(args)[:150]):
            self.compare(x,y)
            self.compare(snapshot(self.mcp_db),snapshot(self.db))
        return y

    def start(self):
        self.both("mem_session_start", id="s", project=" BlOoDmEm ", directory="/tmp")

    def test_schema(self):
        self.start()
        def catalog(path):
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute("pragma journal_mode").fetchone()[0],"wal")
                self.assertEqual(db.execute("pragma user_version").fetchone()[0],2)
                # Compare DDL tokens, including the tokenizer, column constraints,
                # defaults and trigger timing.
                return {name: sql.split() for name,sql in db.execute(
                    "select name,sql from sqlite_master where sql is not null")}
        original = catalog(self.mcp_db)
        port = catalog(self.db)
        self.assertEqual(set(port),set(original))
        self.assertEqual(len(port),51)
        for k in port:
            self.assertEqual(original[k],port[k],k)

    def test_trigger_repair(self):
        self.start()
        self.both("mem_save",session_id="s",content="before",title="title")
        for path in [self.db,self.mcp_db]:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("drop trigger obs_fts_update_insert")
        self.both("migrate")
        self.both("mem_update",id=1,expected_project="bloodmem",content="after")
        self.assertIsNone(self.both("mem_search",query="before"))
        self.assertEqual(len(self.both("mem_search",query="after")),1)

    def test_versions_delete_and_replay(self):
        self.start()
        p = dict(session_id="s", type="architecture", title="Auth architecture",
                 content="Use middleware for JWT validation.", project="bloodmem",
                 scope="project", topic_key="Architecture/Auth-Model")
        self.assertEqual(self.both("mem_save", **p),1)
        p.update(content="Move auth to gateway + middleware chain.",operation_id="req")
        self.assertEqual(self.both("mem_save", **p),1)
        self.assertEqual(self.both("mem_save", **p),1)
        self.assertIn("error",self.both("mem_save", **dict(p,title="conflict")))
        self.both("mem_search",query="architecture/auth-model")
        self.both("mem_search",query="JWT")
        owner = dict(id=1,expected_project="BLOODMEM")
        for patch in [dict(type="decision"),dict(title="V2"),dict(find="gateway",replace="proxy"),
                      dict(find="absent",replace="y"),dict(content=" "),dict(project="other"),
                      dict(find="proxy"),dict(content="Edited <private>secret</private>")]:
            self.both("mem_update",**owner,**patch)
        self.assertEqual(len(self.both("mem_versions",id=1)),4)
        self.both("mem_pin",**owner)
        self.both("mem_export")
        self.both("mem_review",**owner)
        self.both("mem_unpin",**owner)
        self.both("mem_delete",id=1,expected_project="other")
        self.both("mem_delete",**owner)
        self.both("mem_get_observation",id=1)
        self.both("mem_search",query="Edited")
        self.both("mem_save",**p)
        self.both("mem_versions",id=1)
        self.both("mem_delete_session",id="s")
        self.both("mem_delete",**owner,hard_delete=True)
        self.both("mem_versions",id=1)
        self.both("mem_delete_session",id="s")

    def test_ownership_dedupe_and_scope(self):
        self.start()
        self.both("mem_session_start",id="b",project=" Cafe\u0301--API__Team ")
        self.both("mem_get_session",id="b")
        self.both("mem_session_start",id="s",project="outside")
        base = dict(title="Café do Sul",type="note",content="Olá   mundo",session_id="s", org="red")
        for change in [{},{"content":"OLÁ\nmundo"},{"scope":" Personal "},{"scope":"global"},
                       {"org":"blue"},{"session_id":"b"},{"project":"café-api_team"},{"title":" "}]:
            self.both("mem_save",**dict(base,**change))
        self.assertEqual(self.both("mem_get_observation",id=1)["duplicate_count"],2)
        for filters in [dict(project="bloodmem",scope="personal"),dict(project="CAFÉ-API_TEAM"),
                        dict(type="task"),dict(scope="global",org="red"),dict(org="blue"),dict(match_mode="bad")]:
            self.both("mem_search",query="cafe",**filters)
        self.both("mem_stats",project="bloodmem")
        self.both("mem_recent",project="bloodmem",scope="personal")
        self.both("mem_timeline",observation_id=2,project="bloodmem")
        self.both("mem_timeline",observation_id=2,project="other")
        self.both("mem_export",project="bloodmem")
        for path in [self.db,self.mcp_db]:
            with closing(sqlite3.connect(path)) as c, c:
                c.execute("update observations set created_at='2001-02-03 04:05:06' where id=1")
        self.assertEqual(self.both("mem_save",**base),6)
        self.both("mem_session_end",id="s",summary="done")
        self.both("mem_session_start",id="s",project="bloodmem")

    def test_runtime_projects(self):
        for project in ("west","east"):
            self.both("mem_session_start",id="session-"+project,project=project)
            self.both("mem_save",session_id="session-"+project,project=project,scope="project",
                      topic_key="style/footer",title="footer",content="footer "+project)
        for project in ("west","east"):
            hits=self.both("mem_search",project=project,scope="project",query="footer",match_mode="any")
            self.assertEqual([(h["session_id"],h["content"]) for h in hits],
                             [("session-"+project,"footer "+project)])
        self.assertIn("error",self.both("mem_save",session_id="session-east",project="west",
                                         title="footer",content="wrong"))

    def test_prompt_origin(self):
        self.start()
        p = dict(session_id="s",source_inbox_id="in-1",
                 content="a <private>x <private>y</private>"+"b"*2100+" PIN=42</private> z")
        self.both("mem_save_prompt",**p)
        self.both("mem_save_prompt",**dict(p,content="retry"))
        self.both("mem_search_prompts",query="redacted")
        self.both("mem_search_prompts",query="a z",project="bloodmem")
        data = self.both("mem_export")
        self.assertEqual(data["prompts"][0]["content"],"a [REDACTED] z")
        self.both("mem_delete_prompt",id=1)
        self.both("mem_delete_prompt",id=1)
        self.both("mem_save_prompt",**p)
        self.both("mem_export")

    def test_shared_session(self):
        self.both("mem_session_start",id="s",project="beta",ownership_mode="shared")
        for project in ["beta","alpha","beta","beta"]:
            self.both("mem_save",session_id="s",project=project,content=project,title='hello"world')
        self.both("mem_session_end",id="s",summary="mixed content")
        for query in ['hello"world','"hello""world"']:
            self.both("mem_search",query=query,match_mode="any",project="alpha")
        scoped = self.both("mem_timeline",observation_id=1,project="beta")
        self.assertIsNone(scoped["session_info"])
        self.assertEqual(scoped["total_in_range"],1)
        self.both("mem_export",project="alpha")

    def test_short_terms(self):
        self.start()
        for title,body in [
            ("Migration de datos","migration de esquema"),
            ("Migration only","schema work"),
            ("Notas de equipo","resumen de varios temas sin relación, con una mención a migration al final del texto"),
            ("Resumen de la semana","lista de tareas"),
            ("Avance 50% migration","schema work")]:
            self.both("mem_save",session_id="s",type="bugfix",title=title,content=body)
        for query,mode in [("zzzz de","any"),("zzzz de",""),("de migration","all"),
                           ("migration %","all"),("de la","all"),("de zz","any"),
                           ("migration de",""),("de zz",""),("mencion",""),('mi"gration',"all"),
                           ("¿migration?","any"),("migration"+" x"*767,"all"),("migration"+" x"*768,"all")]:
            self.both("mem_search",query=query,match_mode=mode)

    def test_inbox_tombstone_owner(self):
        self.both("mem_import",data=dict(
            sessions=[dict(id="s",project="beta",directory="/tmp",started_at="2024-01-01")],
            prompts=[dict(id=1,sync_id="original",session_id="s",project="beta",
                          source_inbox_id="in-1",content="Hello",created_at="2024-01-02")]))
        tomb = dict(sync_id="alias",session_id="s",source_inbox_id="in-1",deleted_at="2024-01-03")
        self.assertIn("error",self.both("mem_import",data=dict(
            prompt_tombstones=[dict(tomb,project="other")])))
        self.assertEqual(self.both("mem_stats")["total_prompts"],1)
        self.both("mem_import",data=dict(prompt_tombstones=[dict(tomb,project="beta")]))
        self.assertEqual(len(self.both("mem_export")["prompt_tombstones"]),2)

    def test_consolidation_cycle(self):
        def seed(ref, date):
            self.both("mem_import",data={"sessions":[dict(id="s",project="beta",started_at="2024-01-01")],
                "observations":[dict(sync_id="obs-abc",session_id="s",project="beta",title="One",
                    content="one",created_at="2024-01-01",updated_at="2024-01-01"),
                    dict(sync_id="obs-100",session_id="s",project="beta",title="Two",
                    content="two\n## consolidated_from\n- "+ref,created_at="2024-01-02",updated_at=date)]})
        seed("obs-abcdef","2024-02-01")
        self.assertIn("fingerprint",self.both("mem_consolidate",ids=[1,2],expected_project="beta"))
        seed("obs-abc","2024-02-02")
        self.assertIn("error",self.both("mem_consolidate",ids=[1,2],expected_project="beta"))

    def test_import_and_provenance(self):
        data = {"version":"0.2.0","sessions":[dict(id="s",project="beta",directory="  ",started_at="2024-01-01")],
                "observations":[dict(id=10+i,sync_id=f"obs-000000000000000{i}",session_id="s",project="beta",
                type="note",title=f"T{i}",content=f"abc & {i}",created_at="2024-02-01",updated_at="2024-03-01",
                pinned=i==1,org="foo",scope="project",revision_count=2,duplicate_count=1) for i in [1,2]],
                "prompts":[dict(id=8,sync_id="p",source_inbox_id="i",session_id="s",content="abc",project="beta",created_at="2024-02-01")]}
        self.both("mem_import",data=data)
        self.both("mem_import",data=data)
        self.both("mem_get_by_sync_id",sync_id="obs-0000000000000001")
        self.both("mem_prompt_source",sync_id="p")
        self.both("mem_recent_prompts",project="beta")
        for path in [self.db,self.mcp_db]:
            with closing(sqlite3.connect(path)) as c, c:
                c.execute("update observations set review_after='2020-01-01 00:00:00' where id=2")
        self.assertEqual([o["id"] for o in self.both("mem_needs_review",project="beta")],[2])
        self.both("mem_import",data=dict(data,version="9"))
        self.both("mem_import",data={"sessions":[dict(id="bad",directory=None)]})
        newer = dict(data["observations"][0],updated_at="2024-03-01T00:00:00.000000001Z",title="New")
        del newer["org"]
        self.both("mem_import",data={"observations":[newer]})
        self.both("mem_export")
        p = dict(ids=[1,2],expected_project="beta")
        plan = self.both("mem_consolidate",**p)
        self.both("mem_consolidate",**p,confirm=True,fingerprint="changed")
        self.both("mem_consolidate",**p,confirm=True,fingerprint=plan["fingerprint"])
        self.both("mem_export")
        self.both("mem_delete",id=1,expected_project="beta",hard_delete=True)
        self.both("mem_import",data={"prompt_tombstones":[dict(sync_id="p",session_id="s",project="beta",source_inbox_id="i",deleted_at="2024-04-01")]})
        self.both("mem_prompt_source",sync_id="p")
        self.both("mem_import",data=data)
        self.both("mem_export")

    def test_exchange_real_backups(self):
        # Use a separate database export as input, without rewriting identifiers or dates.
        run([BIN,self.root/"source.db","mem_session_start","-"], dict(id="x",project="example"))
        run([BIN,self.root/"source.db","mem_save","-"], dict(session_id="x",content="alpha",title="title"))
        run([BIN,self.root/"source.db","mem_pin","-"], dict(id=1))
        run([BIN,self.root/"source.db","mem_save_prompt","-"], dict(session_id="x",content="question"))
        data = run([BIN,self.root/"source.db","mem_export","-"], {})
        imported = run([BIN,self.db,"import","-"],data)
        self.assertEqual(imported["observations_imported"],1)
        backup = run([BIN,self.db,"mem_export"],{})
        other = self.root/"return"
        result = run([BIN,other,"mem_import","-"],dict(data=backup))
        self.assertEqual(imported,result)
        restored = run([BIN,other,"mem_export","-"],{})
        for item in [data,backup,restored]:
            item.pop("exported_at")
        self.assertEqual(data,backup)
        self.assertEqual(data,restored)

    def test_capture_and_rollback(self):
        evidence = dict(source="config",directory="/work",raw_project="Demo")
        self.both("mem_session_start",id="s",project="demo",project_provenance=evidence)
        obs = dict(session_id="s",title="Source",content="memo",topic_key="source")
        self.both("mem_save",**obs,project_provenance=evidence)
        self.both("mem_save",**obs,project_provenance=dict(source="session"))
        self.both("mem_save_prompt",session_id="s",content="prompt",project_provenance=evidence)
        for kind,num in [("session","s"),("observation","1"),("prompt","1")]:
            self.assertEqual(self.both("mem_provenance",entity_kind=kind,entity_id=num),evidence)
        self.both("mem_save",**obs,project_provenance=dict(source="invalid"))
        self.both("mem_save",session_id="absent",title="Title",content="fault")
        self.both("mem_save",session_id="absent",project="demo",title="Title",content="fault")
        before = snapshot(self.db)
        broken = dict(sessions=[dict(id="new",project="demo")],observations=[dict(id=32,session_id="missing")])
        self.assertIn("error",self.both("mem_import",data=broken))
        self.assertEqual(before,snapshot(self.db))
        self.both("mem_search",query="",match_mode="all")
        self.both("mem_search_prompts",query="")
        self.both("mem_search",query="")

    LEGACY = """
        CREATE TABLE sessions(id TEXT PRIMARY KEY, project TEXT, directory TEXT,
            started_at TEXT DEFAULT CURRENT_TIMESTAMP, ended_at TEXT, summary TEXT);
        CREATE TABLE observations(id INTEGER {key}, sync_id TEXT, session_id TEXT,
            type TEXT, title TEXT, content TEXT, tool_name TEXT, project TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE user_prompts(id INTEGER PRIMARY KEY, session_id TEXT,
            content TEXT, project TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE prompt_tombstones(sync_id TEXT PRIMARY KEY, session_id TEXT,
            project TEXT, deleted_at TEXT);
    """

    def test_duplicate_legacy_ids(self):
        ddl = self.LEGACY.format(key="") + """
            INSERT INTO sessions(id,project,directory) VALUES ('s1','demo','/tmp');
            INSERT INTO observations(id,session_id,project,title,content) VALUES
                (7,'s1','demo','First','duplicate one'),
                (7,'s1','demo','Second','duplicate two');
        """
        fixture = self.root/"legacy-id.db"
        with closing(sqlite3.connect(fixture)) as c, c:
            c.executescript(ddl)
        for path in [self.db,self.mcp_db]:
            shutil.copyfile(fixture,path)
        self.both("migrate")
        self.assertEqual(len(self.both("mem_search",query="duplicate")),2)
        self.both("mem_export")
        self.assertEqual(self.both("mem_save",session_id="s1",title="New",content="after"),9)

    def test_migration(self):
        ddl = self.LEGACY.format(key="PRIMARY KEY")
        fixture = self.root/"legacy.db"
        with closing(sqlite3.connect(fixture)) as c, c:
            c.executescript(ddl)
            c.execute("insert into sessions(id,project,directory) values ('s','bloodmem','/tmp')")
            c.execute("insert into sessions(id,project,directory) values ('manual-save-TEAM--X','team-x','/tmp')")
            c.execute("""insert into observations(sync_id,session_id,type,title,content,project)
                       values ('obs-legacy','s','note','Café','migration',cast('bloodmem' as blob))""")
        for path in [self.db,self.mcp_db]:
            shutil.copyfile(fixture,path)
        self.both("migrate")
        self.both("migrate")
        self.assertEqual(len(self.both("mem_search",query="cafe")),1)
        self.both("mem_export")


if __name__ == "__main__":
    unittest.main(verbosity=2)
