"""Local embedding protocol, independent of weights and inference dependencies."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
import runpy
from threading import Event, Thread
import unittest

local_server = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/embeddings.py"))["local_server"]


class EmbeddingService(unittest.TestCase):
    def setUp(self):
        self.started = Event()
        self.resume = Event()
        self.inputs = []

        def encode(text):
            self.inputs.append(text)
            if text == "slow":
                self.started.set()
                if not self.resume.wait(8):
                    raise ValueError("stalled test")
            return [len(text), 1]

        self.server = local_server(0, "test", encode)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval":0.05})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.resume.set)

    def post(self, value, model="test", **headers):
        client = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            client.request("POST", "/v1/embeddings", json.dumps(dict(input=value,model=model)),
                           {"Content-Type":"application/json",**headers})
            response = client.getresponse()
            body = response.read()
            return response.status, json.loads(body)["data"] if response.status==200 else None
        finally:
            client.close()

    def test_interactive_query_during_reindex(self):
        with ThreadPoolExecutor(max_workers=2) as clients:
            batch = clients.submit(self.post, ["slow","next"])
            try:
                self.assertTrue(self.started.wait(2))
                query = clients.submit(self.post, "now")
                self.assertEqual(query.result(timeout=2),(200,[dict(embedding=[3,1],index=0)]))
                self.assertFalse(batch.done())
            finally:
                self.resume.set()
            self.assertEqual(batch.result(timeout=2),(200,[dict(embedding=[4,1],index=i) for i in range(2)]))
            self.assertEqual(self.inputs,["slow","now","next"])

    def test_rejects_browser_and_invalid_batches_before_inference(self):
        self.assertEqual(self.server.server_address[0],"127.0.0.1")
        self.assertEqual(self.post("query",Origin="https://example.invalid")[0],403)
        self.assertEqual(self.post("query",model="wrong")[0],400)
        for value in ([],["ok",7],["x"]*33):
            self.assertEqual(self.post(value)[0],400)
        self.assertEqual(self.post("á"*34000)[0],413)
        self.assertEqual(self.inputs,[])


if __name__=="__main__":
    unittest.main(verbosity=2)
