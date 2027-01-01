"""Optional local /v1/embeddings service for the native Bloodmem client."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import tempfile
from threading import BoundedSemaphore
from urllib.request import urlopen


# Pin the model and its tokenizer together. No model repository code runs here.
MODELS = {
    "bge-m3": (
        "4de13258303883538bd53b696b452bf8099f0858",
        "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790",
        "0826f8c1ab9edf1801db86c61919d4d108e8bfc0b809ec823ad366882ff0b77d",
    ),
    "multilingual-e5-small": (
        "761b726dd34fb83930e26aab4e9ac3899aa1fa78",
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    ),
    "bge-small-en-v1.5": (
        "ea104dacec62c0de699686887e3f920caeb4f3e3",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
        "6c9c6101a956d62dfb5e7190c538226c0c5bb9cb27b651234b6df063ee7dbfe4",
    ),
}


def model_files(model, root, download):
    folder = root / model
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    revision, *digests = MODELS[model]
    for name, digest in zip(("tokenizer.json", "onnx/model_quantized.onnx"), digests, strict=True):
        path = folder / Path(name).name
        if not path.exists() and download:
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                out = Path(temp) / path.name
                url = f"https://huggingface.co/Xenova/{model}/resolve/{revision}/{name}"
                with urlopen(url, timeout=120) as src, out.open("wb") as target:
                    shutil.copyfileobj(src, target)
                check(out, digest)
                out.replace(path)
        if not path.exists():
            raise SystemExit(f"Missing {path}. Run with --download to fetch the model.")
        check(path, digest)
    return folder


def check(path, digest):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            raise SystemExit(f"Unexpected checksum for {path}")


def encoder(model, folder):
    import numpy as np
    import onnxruntime as rt
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 2
    session = rt.InferenceSession(str(folder / "model_quantized.onnx"), opts, providers=["CPUExecutionProvider"])
    inputs = {i.name for i in session.get_inputs()}

    def embed(text):
        ids = np.asarray([tokenizer.encode(text).ids], dtype=np.int64)
        batch = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
        if "token_type_ids" in inputs:
            batch["token_type_ids"] = np.zeros_like(ids)
        states = session.run(["last_hidden_state"], batch)[0][0]
        vector = states.mean(axis=0) if model.startswith("multilingual-e5") else states[0]
        return (vector / np.linalg.norm(vector)).tolist()
    return embed


class Embeddings(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def do_POST(self):
        if self.path != "/v1/embeddings" or self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 409600:
                return self.send_error(413)
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict) or data.get("model") != self.server.model:
                return self.send_error(400)
            items = data.get("input")
            if isinstance(items, str):
                items = [items]
            if not isinstance(items,list) or not 1<=len(items)<=32 or not all(isinstance(s,str) for s in items):
                return self.send_error(400)
            if sum(len(s.encode()) for s in items)>67000:
                return self.send_error(413)
            vectors = [{"embedding": self.server.embed(s), "index": i} for i,s in enumerate(items)]
            response = json.dumps({"data": vectors}, allow_nan=False).encode()
        except (ValueError, TimeoutError):
            return self.send_error(400)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        try:
            self.wfile.write(response)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The client may have timed out and fallen back to text.


def local_server(port, model, embed):
    # Let an interactive query run while a document is being indexed.
    # The model is shared. Cap concurrent CPU work and release after each
    # passage so a long document cannot monopolize inference.
    slots = BoundedSemaphore(2)

    def encode(text):
        with slots:
            return embed(text)

    server = ThreadingHTTPServer(("127.0.0.1", port), Embeddings)
    server.model = model
    server.embed = encode
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, default="bge-m3")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--cache", type=Path, default=Path.home()/".cache/bloodmem")
    parser.add_argument("--download", action="store_true", help="Download missing weights and tokenizer from Hugging Face")
    args = parser.parse_args()
    folder = model_files(args.model, args.cache, args.download)
    with local_server(args.port, args.model, encoder(args.model, folder)) as server:
        print(f"export BLOODMEM_EMBEDDING_URL=http://127.0.0.1:{server.server_port}/v1/embeddings", flush=True)
        print(f"export BLOODMEM_EMBEDDING_MODEL={args.model}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
