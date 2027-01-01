"""Bloodmem release installer. Run with python3 -I, or via bloodmem update."""

import argparse
import base64
import hashlib
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

REPO = "korefs/bloodmem"
HELPER = "bloodmem-update.py"
WINDOWS = os.name == "nt"
EXE = "bloodmem.exe" if WINDOWS else "bloodmem"
CLI = (EXE, HELPER, "utf8proc-LICENSE.md") if WINDOWS else (EXE, HELPER)
WORKER = ("worker.mjs", "bloodmem.wasm", "wrangler.jsonc")
LIMIT = 64 << 20


class Error(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Error(message)


def semver(value):
    require(
        isinstance(value, str) and re.fullmatch(r"(?:0|[1-9]\d{0,8})(?:\.(?:0|[1-9]\d{0,8})){2}", value, re.ASCII),
        "expected a stable X.Y.Z version",
    )
    return tuple(map(int, value.split(".")))


def store(path, data):
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


class AssetRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        require(
            not req.has_header("Authorization")
            and dest.scheme == "https"
            and dest.netloc in ("release-assets.githubusercontent.com", "objects.githubusercontent.com"),
            "unexpected HTTP redirect",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, token=None, data=None, content_type="application/json", binary=False):
    headers = {
        "User-Agent": "bloodmem-updater",
        "Accept": "application/octet-stream" if binary else "application/json",
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = content_type
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
    req = urllib.request.Request(url, data, headers)
    with urllib.request.build_opener(AssetRedirect).open(req, timeout=30) as response:
        raw = response.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "response exceeds 64 MiB")
    return raw if binary else json.loads(raw)


def latest(current, check):
    try:
        release = request(f"https://api.github.com/repos/{REPO}/releases/latest")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        require(check, "no public stable release found on GitHub")
        print("No public stable release found on GitHub.")
        return
    tag = release["tag_name"]
    require(
        tag.startswith("v") and not release["draft"] and not release["prerelease"],
        "expected a published stable release",
    )
    if semver(tag[1:]) <= semver(current):
        print(f"No newer release (installed v{current}, latest {tag}).")
        return
    print(f"Update available: v{current} -> {tag}")
    if not check:
        return release


def download(release, target, members):
    name = f"bloodmem-{target}.tar.gz"
    assets = [a for a in release["assets"] if a["name"] == name]
    require(len(assets) == 1, f"missing or duplicate {name}")
    asset = assets[0]
    tag = release["tag_name"]
    raw = request(f"https://github.com/{REPO}/releases/download/{tag}/{name}", binary=True)
    require(
        len(raw) == asset["size"] and asset.get("digest") == "sha256:" + hashlib.sha256(raw).hexdigest(),
        f"{name} failed GitHub SHA-256 verification",
    )
    result = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for m in archive:
            require(
                m.name in members and m.name not in result and m.isfile() and 0 < m.size <= LIMIT,
                "invalid release archive",
            )
            result[m.name] = archive.extractfile(m).read()
    require(result.keys() == set(members), "incomplete release archive")
    return result


def identify(info):
    require(info["name"] == "bloodmem", "not a Bloodmem server")
    semver(info["version"])
    return info["version"]


def installed(path):
    # Also works with the original CLI, which did not have a version command.
    frame = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
    result = subprocess.run(
        [path, ":memory:", "mcp"], input=frame, text=True, capture_output=True, timeout=15, check=True
    )
    return identify(json.loads(result.stdout)["result"]["serverInfo"])


def snapshot(db, dest):
    with (
        closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(dest)) as out,
    ):
        src.backup(out)
        require(out.execute("PRAGMA quick_check").fetchall() == [("ok",)], "SQLite backup failed integrity check")


def probe(exe, db):
    run = subprocess.run([exe, db, "mem_stats"], capture_output=True, timeout=120, check=False)
    require(
        run.returncode == 0 and "total_sessions" in json.loads(run.stdout),
        "candidate cannot open the database copy; check runtime libraries and schema compatibility",
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local(exe, home, args):
    root = exe.parent
    prior = root / ".bloodmem-rollback.json"
    require(not any((root / name).is_symlink() for name in CLI), "refusing to replace symlinks")
    current = installed(exe) if exe.exists() else "0.0.0"
    if args.rollback:
        require(prior.is_file(), "no saved local version")
        record = json.loads(prior.read_text())
        require(
            current == record["installed"] and digest(exe) == record["digest"],
            "the executable changed since this update",
        )
        folder = root / record["backup"]
        require(
            folder.parent == root and folder.name.startswith(".bloodmem-") and not folder.is_symlink(),
            "invalid rollback directory",
        )
        files = {}
        for name in CLI:
            if name in record["files"]:
                require(digest(folder / name) == record["files"][name], "rollback checksum mismatch")
                files[name] = (folder / name).read_bytes()
        version = record["previous"]
    else:
        release = latest(current, args.check)
        if not release:
            return
        target = {
            ("Linux", "x86_64"): "linux-x64",
            ("Darwin", "arm64"): "macos-arm64",
            ("Windows", "amd64"): "windows-x64",
            ("Windows", "x86_64"): "windows-x64",
        }.get((platform.system(), platform.machine().lower()))
        require(target, "no binary for this platform; build from source")
        files = download(release, target, CLI)
        version = release["tag_name"][1:]

    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        for name, content in files.items():
            (stage / name).write_bytes(content)
        candidate = stage / EXE
        candidate.chmod(0o755)
        require(installed(candidate) == version, "binary version does not match the release")
        if HELPER in files:
            compile(files[HELPER], HELPER, "exec")
        probe(candidate, stage / "fresh.db")
        databases = [home / "memory.db", *sorted(home.glob("queue-*.db"))]
        for extra in args.db:
            require(extra.is_file(), f"missing database {extra}")
            databases.append(extra.resolve())
        backups = Path(tempfile.mkdtemp(prefix="local-", dir=home / "backups"))
        print(f"Database backups: {backups}")
        for i, db in enumerate(dict.fromkeys(databases)):
            if not db.exists():
                continue
            saved = backups / f"{i}-{db.name}"
            snapshot(db, saved)
            print(f"{db} -> {saved.name}")
            test = stage / f"probe-{i}.db"
            shutil.copyfile(saved, test)
            probe(candidate, test)
        # Keep executable backups beside the install, outside the data directory.
        before = Path(tempfile.mkdtemp(prefix=".bloodmem-", dir=root))
        hashes = {}
        for name in CLI:
            if (root / name).exists():
                shutil.copy2(root / name, before / name)
                hashes[name] = digest(before / name)
        record = {
            "backup": before.name,
            "previous": current,
            "installed": version,
            "files": hashes,
            "digest": digest(candidate),
        }
        changed = []
        try:
            for name in reversed(CLI):
                if name not in files:
                    continue
                # Windows allows renaming the running image, but cannot overwrite it.
                if WINDOWS and name == EXE and name in hashes:
                    os.replace(exe, before / name)
                    changed.append(name)
                    os.rename(candidate, exe)
                else:
                    os.replace(stage / name, root / name)
                    changed.append(name)
            if EXE in hashes:
                store(prior, json.dumps(record).encode())
            else:
                prior.unlink(missing_ok=True)
        except BaseException:
            for name in reversed(changed):
                if name in hashes:
                    os.replace(before / name, root / name)
                else:
                    (root / name).unlink()
            raise
    print(f"Installed Bloodmem v{version} at {exe}. Restart clients. Re-run install for changed hooks.")


def required(key):
    value = os.getenv(key)
    require(value, f"set {key} in the environment")
    return value


def worker_modules(files, version, bindings):
    config = json.loads(files["wrangler.jsonc"])
    require(
        config["migrations"] == [{"tag": "v1", "new_sqlite_classes": ["Memory"]}],
        "this release requires a manual Durable Object migration",
    )
    return {
        "main_module": "worker.mjs",
        "compatibility_date": config["compatibility_date"],
        "bindings": [{"type": "inherit", "name": name, "version_id": version} for name in bindings],
        "modules": [
            {"name": name, "content_type": mime, "content_base64": base64.b64encode(files[name]).decode("ascii")}
            for name, mime in (
                ("worker.mjs", "application/javascript+module"),
                ("bloodmem.wasm", "application/wasm"),
            )
        ],
    }


class Cloud:
    def __init__(self, remote=None):
        self.token = required("BLOODMEM_TOKEN")
        require(re.fullmatch("[a-fA-F0-9]{64}", self.token), "invalid BLOODMEM_TOKEN")
        if remote:
            require(
                re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?/mcp", remote),
                "use an HTTPS Worker URL ending in /mcp",
            )
            self.url = remote
            return
        self.account = required("CLOUDFLARE_ACCOUNT_ID")
        self.name = os.getenv("BLOODMEM_WORKER", "bloodmem")
        self.auth = required("CLOUDFLARE_API_TOKEN")
        require(
            re.fullmatch("[a-f0-9]{32}", self.account) and re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", self.name),
            "invalid Cloudflare account or Worker name",
        )
        sub = self.api("subdomain")["subdomain"]
        require(re.fullmatch("[a-z0-9-]+", sub), "invalid workers.dev subdomain")
        self.url = f"https://{self.name}.{sub}.workers.dev/mcp"
        self.deployments = f"scripts/{self.name}/deployments"
        self.versions = f"workers/{self.name}/versions"

    def api(self, path, data=None):
        body = request(
            f"https://api.cloudflare.com/client/v4/accounts/{self.account}/workers/{path}", self.auth, data
        )
        require(body["success"], "Cloudflare API request failed")
        return body["result"]

    def rpc(self, method, **params):
        body = request(self.url, self.token, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        require("result" in body and not body["result"].get("isError"), f"Worker failed {method}")
        return body["result"]

    def info(self):
        info = self.rpc(
            "initialize",
            protocolVersion="2025-11-25",
            capabilities={},
            clientInfo={"name": "bloodmem-update", "version": "1"},
        )["serverInfo"]
        version = identify(info)
        # Both generations before the first tagged release advertised 0.1.0.
        if version == "0.1.0":
            tools = {t["name"] for t in self.rpc("tools/list")["tools"]}
            return version, 2 if "mem_embed" in tools else 1
        schema = info["_meta"]["bloodmem/schema"]
        require(type(schema) is int and schema > 0, "missing Worker schema")
        return version, schema

    def active(self):
        deployments = self.api(self.deployments)["deployments"]
        require(deployments, "no deployed Worker")
        versions = deployments[0]["versions"]
        require(len(versions) == 1 and versions[0]["percentage"] == 100, "refusing a split deployment")
        return versions[0]["version_id"]

    def bindings(self, vid):
        version = self.api(f"{self.versions}/{vid}")
        bindings = {b["name"]: b for b in version["bindings"]}
        mem = bindings.get("MEMORY", {})
        require(
            mem.get("type") == "durable_object_namespace"
            and mem.get("class_name") == "Memory"
            and mem.get("script_name") in (None, "", self.name)
            and bindings.get("BLOODMEM_TOKEN", {}).get("type") == "secret_text",
            "expected the existing Bloodmem Memory binding and token",
        )
        return bindings

    def backup(self, home, active):
        result = self.rpc("tools/call", name="mem_export", arguments={})
        snapshot = json.loads(result["content"][0]["text"])
        require(
            isinstance(snapshot.get("observations"), list) and "sessions" in snapshot and "prompts" in snapshot,
            "incomplete Worker export",
        )
        folder = Path(tempfile.mkdtemp(prefix=f"cloud-{self.name}-", dir=home / "backups"))
        store(folder / "memory.json", json.dumps(snapshot).encode())
        store(folder / "version", active.encode())
        print(f"Worker JSON backup: {folder} (not a full SQLite snapshot)")

    def change(self, home, args):
        if args.check:
            current, _ = self.info()
            print(f"{self.url} v{current}")
            latest(current, True)
            return
        active = self.active()
        bindings = self.bindings(active)
        current, schema = self.info()
        print(f"{self.url} v{current} ({active})")
        history = home / f"worker-{self.account}-{self.name}.json"
        pending = history.with_suffix(".pending")
        if pending.exists() and json.loads(pending.read_text())["active"] == active:
            os.replace(pending, history)
        if args.rollback:
            require(history.is_file(), "no saved Worker version")
            prior = json.loads(history.read_text())
            require(prior["active"] == active and prior["version"] == current, "Worker changed since this update")
            require(prior["schema"] == schema, "previous Worker is incompatible with the current schema")
            target, version = prior["previous"], prior["previous_version"]
        else:
            release = latest(current, args.check)
            if not release:
                return
            files = download(release, "cloudflare", WORKER)
            version = release["tag_name"][1:]
            payload = worker_modules(files, active, bindings)
        self.backup(home, active)
        if not args.rollback:
            target = self.api(self.versions, payload)["id"]
        require(self.bindings(target) == bindings, "target Worker bindings differ")
        require(self.active() == active, "deployment changed during update")
        # Save both IDs before switching traffic, including on an uncertain HTTP outcome.
        record = {
            "active": target,
            "version": version,
            "previous": active,
            "previous_version": current,
            "schema": schema,
        }
        store(pending, json.dumps(record).encode())
        print(f"Switching {active} -> {target}. Recovery record: {pending}")
        self.api(
            self.deployments, {"strategy": "percentage", "versions": [{"version_id": target, "percentage": 100}]}
        )
        for delay in (0, 1, 2, 4, 8, 15):
            time.sleep(delay)
            try:
                if self.active() == target and self.info()[0] == version:
                    self.rpc("tools/call", name="mem_stats", arguments={})
                    os.replace(pending, history)
                    print(f"Worker v{version} verified. Recovery record: {history}")
                    return
            except (urllib.error.URLError, TimeoutError, Error):
                continue
        raise Error("deployment submitted but not verified; inspect Cloudflare deployments before retrying")


def main():
    parser = argparse.ArgumentParser(prog="bloodmem update", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="compare with the latest stable GitHub release")
    mode.add_argument("--rollback", action="store_true", help="switch to the previous compatible version")
    parser.add_argument("--cloud", action="store_true", help="target the existing workers.dev deployment")
    parser.add_argument("--remote", help="check this HTTPS /mcp endpoint with BLOODMEM_TOKEN alone")
    parser.add_argument(
        "--db", type=Path, action="append", default=[], help="also back up and test this local database"
    )
    args = parser.parse_args()
    require(
        args.remote is None or (args.remote and args.cloud and args.check), "--remote requires --cloud --check"
    )
    require(not args.db or not (args.cloud or args.check), "--db is only for local updates and rollbacks")
    if WINDOWS:
        base = Path(required("LOCALAPPDATA"))
        require(base.is_absolute(), "use an absolute LOCALAPPDATA")
        default_home, default_bin = base / "Bloodmem", base / "Programs/Bloodmem"
    else:
        os.umask(0o077)
        default_home, default_bin = Path.home() / ".local/share/bloodmem", Path.home() / ".local/bin"
    home = Path(os.getenv("BLOODMEM_HOME") or default_home)
    require(home.is_absolute(), "use an absolute BLOODMEM_HOME")
    script = Path(__file__).resolve()
    exe = (script.parent if script.name == HELPER else default_bin) / EXE

    def execute():
        if args.cloud:
            Cloud(args.remote).change(home, args)
        else:
            local(exe, home, args)

    if args.check:
        return execute()
    (home / "backups").mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_dir = home if args.cloud else exe.parent
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / ".bloodmem-update.lock").open("a") as lock:
        if WINDOWS:
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute()


if __name__ == "__main__":
    try:
        main()
    except (
        Error,
        OSError,
        ValueError,
        SyntaxError,
        subprocess.SubprocessError,
        sqlite3.Error,
        tarfile.TarError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
    ) as e:
        sys.exit(f"Update failed: {e}")
