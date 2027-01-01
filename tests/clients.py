"""Optional end-to-end test of locally installed clients against a loopback model.

Use only fresh homes, generated hooks and fixed text responses. No client gets
real credentials, no model generates commands, and no existing config is read.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

BIN = Path(__file__).resolve().parents[1] / "bin/bloodmem"
CLIENTS = {"codex": "codex", "opencode": "opencode", "claude-code": "claude"}
ANSWERS = {
    "codex": "We decided to use ZIRCON-782 in billing.",
    "opencode": "Fixed the billing page with CEDAR-450.",
    "claude-code": "We chose OLIVE-917 for the billing pipeline.",
}


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.end_headers()

    def do_GET(self):
        self.send("application/json")
        self.wfile.write(b'{"data":[]}')

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Content-Encoding") == "zstd":
            body = subprocess.check_output(["zstd", "-qd"], input=body)
        self.server.requests.append(body.decode())
        # A fixed tool call in the temporary project, followed by a fixed
        # answer. Background requests (titles, etc.) do not advertise tools.
        use_tool = getattr(self.server, "tool", False) and json.loads(body).get("tools")
        if use_tool:
            self.server.tool = False
        text = self.server.text
        if self.path.endswith("/responses"):
            item = dict(type="message", id="msg_1", role="assistant", content=[dict(type="output_text", text=text)])
            events = [
                dict(type="response.created", response=dict(id="resp_1")),
                dict(type="response.output_item.added", output_index=0, item=dict(item, content=[])),
                dict(type="response.output_text.delta", item_id="msg_1", output_index=0, content_index=0, delta=text),
                dict(type="response.output_item.done", output_index=0, item=item),
                dict(type="response.completed", response=dict(id="resp_1", status="completed", output=[item])),
            ]
            if use_tool:
                item = dict(type="function_call", id="fc_1", name="exec_command", call_id="call_1",
                            arguments=json.dumps(dict(cmd="make test")))
                events = [events[0],dict(type="response.output_item.added",output_index=0,item=dict(item,arguments="")),
                          dict(type="response.function_call_arguments.delta",output_index=0,item_id="fc_1",delta=item["arguments"]),
                          dict(type="response.output_item.done",output_index=0,item=item),
                          dict(type="response.completed",response=dict(id="resp_1",status="completed",output=[item]))]
        elif self.path.startswith("/v1/messages"):
            msg = dict(id="msg_local", type="message", role="assistant", content=[], model="claude-sonnet-4-6",
                       stop_reason=None, stop_sequence=None, usage=dict(input_tokens=12, output_tokens=0))
            events = [
                dict(type="message_start", message=msg),
                dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
                dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text)),
                dict(type="content_block_stop", index=0),
                dict(type="message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None), usage=dict(output_tokens=9)),
                dict(type="message_stop"),
            ]
            if use_tool:
                events[1]["content_block"]=dict(type="tool_use",id="toolu_1",name="Read",input={})
                events[2]["delta"]=dict(type="input_json_delta",partial_json=json.dumps({"file_path":self.server.file}))
                events[4]["delta"]["stop_reason"]="tool_use"
        elif self.path.endswith("/chat/completions"):
            obj = dict(id="test1", model="test", created=int(time.time()), object="chat.completion",
                       usage=dict(prompt_tokens=5, completion_tokens=4, total_tokens=9))
            if not json.loads(body).get("stream"):
                self.send("application/json")
                obj["choices"] = [dict(index=0, finish_reason="stop", message=dict(role="assistant", content=text))]
                self.wfile.write(json.dumps(obj).encode())
                return
            self.send("text/event-stream")
            obj["object"] = "chat.completion.chunk"
            delta, finish = {"role": "assistant", "content": text}, "stop"
            if use_tool:
                fn=dict(name="read",arguments=json.dumps({"path":self.server.file}))
                delta=dict(role="assistant",tool_calls=[dict(index=0,id="call_1",type="function",function=fn)])
                finish="tool_calls"
            for delta, reason in [(delta, None), ({}, finish)]:
                obj["choices"] = [dict(index=0, delta=delta, finish_reason=reason)]
                self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        else:
            return self.send_error(404)
        self.send("text/event-stream")
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


def run(clients, home, server, problems):
    base = f"http://127.0.0.1:{server.server_port}"
    work = home / "shop"
    work.mkdir()
    (work/"Makefile").write_text("test:\n\t@echo '9 passed'\n")
    (work/"rates.txt").write_text("Unstored content marker: HAZEL-415")
    server.file=str(work/"rates.txt")
    env = dict(PATH=os.environ["PATH"], HOME=str(home), CODEX_HOME=str(home/".codex"), BLOODMEM_PROJECT="testshop",
               OPENCODE_DISABLE_MODELS_FETCH="1", OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
               ANTHROPIC_BASE_URL=base, ANTHROPIC_AUTH_TOKEN="fixture", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               DISABLE_AUTOUPDATER="1", DISABLE_TELEMETRY="1", NO_COLOR="1", NO_PROXY="127.0.0.1,localhost",
               HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")

    def execute(*args):
        p = subprocess.run(args, env=env, cwd=work, stdin=subprocess.DEVNULL, timeout=60, capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(f"{args[0]} failed: {p.stderr[-900:]}")
        return p.stdout

    commands = {}
    for client in clients:
        exe = CLIENTS[client]
        if not shutil.which(exe):
            raise SystemExit(f"Install {exe} or pass only installed client names")
        if client == "codex":
            (home / ".codex").mkdir()
            (home / ".codex/config.toml").write_text(f"""
model = "gpt-5.1-codex"
model_provider = "fake"
[model_providers.fake]
name = "Fake"
base_url = "{base}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
""")
            # This one invocation trusts only our just-generated temporary
            # hooks. Tool execution stays in the read-only sandbox.
            cmd = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only",
                   "--dangerously-bypass-hook-trust"]
        elif client == "opencode":
            config = home / ".config/opencode"
            config.mkdir(parents=True)
            provider = dict(name="fake", npm="@ai-sdk/openai-compatible", options=dict(baseURL=base+"/v1", apiKey="fixture"),
                            models={"test":dict(name="test",limit=dict(context=64000,output=512))})
            (config / "opencode.json").write_text(json.dumps(dict(provider={"fake":provider},model="fake/test",
                                                              small_model="fake/test",autoupdate=False)))
            cmd = ["opencode", "run", "-m", "fake/test", "--format", "json"]
        else:
            cmd = ["claude", "-p", "--model", "claude-sonnet-4-6", "--max-turns", "1"]
        execute(BIN, "install", "--ide", client)
        commands[client] = cmd
        server.text = ANSWERS[client]
        for prompt in ["Prefiro usar JACARANDA-47 para emitir recibos.", "Qual código usamos no billing?"]:
            server.requests = []
            execute(*cmd, prompt, *(["--tools", ""] if client=="claude-code" else []))
            data = json.loads(execute(BIN, home/".local/share/bloodmem/memory.db", "mem_export"))
            sessions = [s for s in data["sessions"] or [] if s["id"].startswith("auto-"+client+"-")]
            if not sessions or not all(s.get("ended_at") for s in sessions):
                raise AssertionError(f"{client} failed to close its session")
            if server.text not in [r["content"] for r in data["observations"] or []]:
                raise AssertionError(f"{client} did not save its reply")
        answers = "\n".join(server.requests)
        if len(sessions)!=2 or not all(ANSWERS[x] in answers for x in clients[:clients.index(client)+1]):
            raise AssertionError(f"{client} did not recall billing evidence across processes")
        server.requests=[]
        server.tool=True
        if client=="claude-code":
            execute(*cmd[:-1],"2","Inspect rates.txt","--tools","Read","--allowedTools","Read")
        else:
            execute(*cmd,"Run make test" if client=="codex" else "Inspect rates.txt")
        data=json.loads(execute(BIN,home/".local/share/bloodmem/memory.db","mem_export"))
        expected = "make test reported 9 passed" if client=="codex" else "Read file: rates.txt"
        records=[r for r in data["observations"] if r["session_id"].startswith(f"auto-{client}-")]
        if not any(r["content"]==expected for r in records) or "HAZEL-415" in str(data):
            raise AssertionError(f"{client} tool evidence mismatch: {[r['content'] for r in records]}")
        print(execute(exe,"--version").strip(), "captured and recalled project evidence")

    if problems:
        from continuity import contains
        # A new process must see the fact before producing a word. In brief
        # mode only the first user request contains the missing requirement.
        for i, (name, first, reply, second, needs, brief) in enumerate(problems):
            source, target = clients[i%len(clients)], clients[(i+1)%len(clients)]
            env["BLOODMEM_PROJECT"] = name + ("-brief" if brief else "")
            if brief:
                env["BLOODMEM_CAPTURE_PROMPTS"]="1"
            for client, prompt, answer in [(source,first,reply), (target,second,"Done.")]:
                server.text = answer
                server.requests = []
                execute(*commands[client],prompt,*(["--tools",""] if client=="claude-code" else []))
                env.pop("BLOODMEM_CAPTURE_PROMPTS",None)
            if contains(second,needs) or not any(contains(request, needs) for request in server.requests):
                raise AssertionError(f"{name} missing from second process, {source} to {target}")
            print(env["BLOODMEM_PROJECT"], source, "to", target, "received all required fragments")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clients",nargs="*")
    parser.add_argument("--continuity", action="store_true",help="Run six upstream handoffs and three brief-answer variants")
    parser.add_argument("--tasks",type=Path,help="Local folder with the upstream TOML task descriptions")
    options=parser.parse_args()
    clients = options.clients or list(CLIENTS)
    problems=[]
    if options.continuity:
        from continuity import tasks
        problems=[(*task, brief) for brief in (False,True) for task in tasks(options.tasks,brief)]
    if not set(clients).issubset(CLIENTS) or len(clients)!=len(set(clients)):
        raise SystemExit("usage: python3 tests/clients.py [codex] [opencode] [claude-code]")
    # Codex refuses to create its own helper binaries under /tmp.
    with tempfile.TemporaryDirectory(dir=Path.home()) as root, ThreadingHTTPServer(("127.0.0.1",0), Provider) as server:
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            run(clients, Path(root), server, problems)
        finally:
            server.shutdown()
            thread.join()
