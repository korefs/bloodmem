"""Black-box installer and automatic memory tests. Never touch a real agent home."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess as sp
import tempfile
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
        return self.cmd(*cmd[1:],data=json.dumps(dict(hook_event_name=event,session_id=host,**fields)))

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
        self.assertEqual(len(json.loads(self.cmd("bridge",self.db,data=json.dumps(msg)+"\n"))["result"]["tools"]),28)

    @unittest.skipUnless(shutil.which("node"), "OpenCode adapter test needs Node.js")
    def test_opencode(self):
        self.cmd("install","--ide","opencode")
        file=self.home/".config/opencode/plugins/bloodmem.js"
        sp.run(["node",Path(__file__).with_name("opencode.mjs"),file],cwd=self.home,env=self.env,check=True,timeout=15)
        self.assertIn("LARANJA-71",self.cmd(self.db,"mem_export"))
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
                quotes=["Use cache key ESMERALDA-83.", "Invented statement."]
                reply={"choices":[{"message":{"content":json.dumps(quotes)}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())
        with HTTPServer(("127.0.0.1",0),Model) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                self.env.update(BLOODMEM_MODEL="test", BLOODMEM_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
                self.cmd("install","--ide","codex")
                self.hook("Stop",last_assistant_message="password: private")
                self.hook("Stop",last_assistant_message="Finished. Use cache key ESMERALDA-83.")
                self.assertEqual(seen, ["Finished. Use cache key ESMERALDA-83."])
                data=json.loads(self.cmd(self.db,"mem_export"))
                self.assertEqual(data["observations"][0]["content"],"Use cache key ESMERALDA-83.")
            finally:
                server.shutdown()
                thread.join()

    def test_extractor(self):
        self.cmd("install","--ide","codex")
        command=self.home/"extract"
        command.write_text("#!/bin/sh\ncat >/dev/null\necho 'Prefer a separate cache per account.'\n")
        command.chmod(0o700)
        self.env["BLOODMEM_EXTRACTOR"]=str(command)
        self.hook("Stop",last_assistant_message="We have been working on the cache.")
        self.assertIn("separate cache",self.hook("SessionStart"))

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
