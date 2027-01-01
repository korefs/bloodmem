"""Offline updates. No network, real credentials or writes outside a temporary home."""

import hashlib
import io
import os
import re
import shlex
import shutil
import sqlite3
import subprocess as sp
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from argparse import Namespace
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import update as u

BIN = ROOT / "bin" / u.EXE
VERSION = re.search(r'version: "([^"]+)"', (ROOT / "core/package.blood").read_text())[1]


def args(**extra):
    return Namespace(**{"rollback": False, "check": False, "db": [], **extra})


def package(files, target):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in files.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    raw = out.getvalue()
    asset = {
        "name": f"bloodmem-{target}.tar.gz",
        "size": len(raw),
        "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
    }
    return {"tag_name": "v" + VERSION, "assets": [asset], "draft": False, "prerelease": False}, raw


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "a user's home"
        self.home = self.root / "data"
        (self.home / "backups").mkdir(parents=True)
        self.exe = self.root / ".local/bin" / u.EXE
        self.exe.parent.mkdir(parents=True)
        self.db = self.home / "memory.db"
        self.helper = self.exe.with_name(u.HELPER)
        self.env = {"HOME": str(self.root), "BLOODMEM_HOME": str(self.home), "PATH": os.environ["PATH"]}
        if u.WINDOWS:
            self.env.update(USERPROFILE=str(self.root), LOCALAPPDATA=str(self.root / "Local"),
                            SystemRoot=os.environ["SystemRoot"], TEMP=str(self.root), TMP=str(self.root))
        # A previous real build can be supplied for the release rehearsal.
        if os.getenv("BLOODMEM_OLD_BIN"):
            shutil.copy2(os.environ["BLOODMEM_OLD_BIN"], self.exe)
        elif u.WINDOWS:
            # Keep a runnable PE for the rollback test without needing an older release.
            self.exe.write_bytes(BIN.read_bytes() + b"previous")
            latest = u.latest

            def check(current, only_check):
                if self.exe.exists() and self.exe.read_bytes() == self.old and current == VERSION:
                    current = "0.1.0"
                return latest(current, only_check)

            mock_release = patch.object(u, "latest", check)
            mock_release.start()
            self.addCleanup(mock_release.stop)
        else:
            self.exe.write_text(
                f"""#!/bin/sh
if [ "$2" = mcp ]; then
  echo '{{"result":{{"serverInfo":{{"name":"bloodmem","version":"0.1.0"}}}}}}'
  exit
fi
exec {shlex.quote(str(BIN))} "$@"
"""
            )
            self.exe.chmod(0o755)
        self.old = self.exe.read_bytes()
        files = {f: (BIN.parent / f).read_bytes() for f in u.CLI}
        target = {"linux": "linux-x64", "darwin": "macos-arm64", "win32": "windows-x64"}
        self.release, self.raw = package(files, target[sys.platform])
        self.output = io.StringIO()
        cm = redirect_stdout(self.output)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        mock = patch.object(u, "request", side_effect=self.respond)
        self.request = mock.start()
        self.addCleanup(mock.stop)

    def respond(self, url, token=None, data=None, **kw):
        if url == "https://api.github.com/repos/korefs/bloodmem/releases/latest":
            self.assertIsNone(token)
            return self.release
        if url.startswith(f"https://github.com/korefs/bloodmem/releases/download/v{VERSION}/"):
            self.assertIsNone(token)
            return self.raw
        self.fail(url)

    def cmd(self, *cmd):
        return sp.run(cmd, env=self.env, cwd=self.root, text=True, capture_output=True, timeout=20, check=False)

    def test_cli_and_mcp_versions_and_help(self):
        self.assertEqual(self.cmd(BIN, "version").stdout.strip(), VERSION)
        self.assertEqual(self.cmd(BIN, "--version").stdout.strip(), VERSION)
        self.assertEqual(u.installed(BIN), VERSION)
        shutil.copy2(BIN, self.exe)
        shutil.copy2(BIN.parent / u.HELPER, self.helper)
        self.assertIn("--rollback", self.cmd(self.exe, "update", "--help").stdout)
        self.assertNotEqual(self.cmd(self.exe, "update", "--rollback", "--check").returncode, 0)
        self.assertIn("no saved local version", self.cmd(self.exe, "update", "--rollback").stderr)
        self.assertIn("BLOODMEM_TOKEN", self.cmd(self.exe, "update", "--cloud").stderr)
        self.assertEqual((ROOT / "scripts/update.py").read_bytes(), (BIN.parent / u.HELPER).read_bytes())

    def test_initial_install_and_repeated_update(self):
        self.exe.unlink()
        u.local(self.exe, self.home, args())
        self.assertEqual(self.cmd(self.exe, "version").stdout.strip(), VERSION)
        self.assertFalse((self.exe.parent / ".bloodmem-rollback.json").exists())
        self.request.reset_mock()
        u.local(self.exe, self.home, args())
        self.assertEqual(self.request.call_count, 1)
        self.assertFalse(self.db.exists())

    @unittest.skipUnless(u.WINDOWS, "Windows locks the running image")
    def test_replace_running_exe(self):
        u.local(self.exe, self.home, args())
        result = self.cmd(self.exe, "update", "--rollback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.exe.read_bytes(), self.old)

    def test_notice_only_when_opted_in(self):
        shutil.copy2(BIN, self.exe)
        self.helper.write_text('import sys; print("notice", sys.argv[1:]); sys.exit(1)')
        command = [self.exe, "status", "--ide", "codex"]
        self.assertNotIn("notice", self.cmd(*command).stdout)
        self.env["BLOODMEM_UPDATE_CHECK"] = "1"
        result = self.cmd(*command)
        self.assertIn("notice ['--check']", result.stdout)
        self.assertEqual(result.returncode, 0)

    def test_update_and_rollback_preserve_wal_and_later_writes(self):
        sp.run([BIN, self.db, "mem_session_start", '{"id":"s","project":"p"}'], check=True, capture_output=True)
        extra = self.root / "other.db"
        queue = self.home / "queue-demo.db"
        for db in (extra, queue):
            sp.run([BIN, db, "mem_stats"], check=True, capture_output=True)
        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("update sessions set summary='in WAL'")
            writer.commit()
            self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
            u.local(self.exe, self.home, args(db=[extra]))
            self.assertEqual(self.exe.read_bytes(), BIN.read_bytes())
            self.assertIn("--cloud", self.cmd(self.exe, "update", "--help").stdout)
            backups = list((self.home / "backups").glob("*/*.db"))
            self.assertEqual(len(backups), 3)
            backup = next(p for p in backups if p.name.endswith("-memory.db"))
            with closing(sqlite3.connect(backup)) as b:
                self.assertEqual(b.execute("select summary from sessions").fetchone(), ("in WAL",))
            writer.execute("update sessions set summary='later'")
            writer.commit()
        self.request.reset_mock()
        u.local(self.exe, self.home, args(rollback=True, db=[extra]))
        self.request.assert_not_called()
        self.assertEqual(self.exe.read_bytes(), self.old)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("select summary from sessions").fetchone(), ("later",))

    if os.getenv("BLOODMEM_V1_BIN"):

        def test_migration_defers_live_writes_and_blocks_legacy_rollback(self):
            legacy = Path(os.environ["BLOODMEM_V1_BIN"])
            shutil.copy2(legacy, self.exe)
            self.assertEqual(
                self.cmd(self.exe, self.db, "mem_session_start", '{"id":"s","project":"p"}').returncode, 0
            )
            note = '{"session_id":"s","project":"p","title":"legacy","content":"legacy evidence"}'
            self.assertEqual(self.cmd(self.exe, self.db, "mem_save", note).returncode, 0)
            u.local(self.exe, self.home, args())
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute("pragma user_version").fetchone()[0], 1)
            (saved,) = (self.home / "backups").glob("*/0-memory.db")
            query = ("mem_search", '{"query":"legacy"}')
            self.assertIn("legacy evidence", self.cmd(self.exe, self.db, *query).stdout)
            result = self.cmd(self.exe, "update", "--rollback")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("schema compatibility", result.stderr)
            self.assertEqual(u.installed(self.exe), VERSION)
            self.assertIn("legacy evidence", self.cmd(legacy, saved, *query).stdout)

    def test_check_newer_installed_and_no_release(self):
        u.local(self.exe, self.home, args(check=True))
        self.assertIn("Update available", self.output.getvalue())
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.exe.read_bytes(), self.old)
        self.assertIsNone(u.latest("1.0.0", False))
        self.assertGreater(u.semver("0.10.0"), u.semver("0.9.9"))
        self.request.side_effect = urllib.error.HTTPError("url", 404, "missing", {}, None)
        self.assertIsNone(u.latest(VERSION, True))
        with self.assertRaises(u.Error):
            u.latest(VERSION, False)
        for tag in ("v1.2.3", "1.2.3-rc", "1.0.0/../main", "01.02.3"):
            with self.assertRaises(u.Error):
                u.semver(tag)

    def test_reject_corrupt_download_and_malformed_archive(self):
        self.raw += b"x"
        with self.assertRaisesRegex(u.Error, "SHA-256"):
            u.local(self.exe, self.home, args())
        for entries in ({"../outside": b"attack"}, {"bloodmem": b"incomplete"}):
            rel, self.raw = package(entries, "fake")
            with self.assertRaises(u.Error):
                u.download(rel, "fake", u.CLI)
        self.assertFalse((self.root / "outside").exists())
        self.assertEqual(self.exe.read_bytes(), self.old)

    def test_authenticated_redirect_blocked(self):
        req = urllib.request.Request("https://example.com", headers={"Authorization": "Bearer secret"})
        with self.assertRaises(u.Error):
            u.AssetRedirect().redirect_request(
                req, None, 302, "", {}, "https://release-assets.githubusercontent.com/file"
            )

    def test_unsupported_schema_and_invalid_backup_stop_before_install(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("pragma user_version=999")
        with self.assertRaisesRegex(u.Error, "schema"):
            u.local(self.exe, self.home, args())
        self.assertEqual(self.exe.read_bytes(), self.old)
        self.db.write_bytes(b"not a database")
        with self.assertRaises(sqlite3.DatabaseError):
            u.local(self.exe, self.home, args())
        self.assertEqual(self.exe.read_bytes(), self.old)

    def test_partial_install_and_tampered_rollback(self):
        self.helper.write_bytes(b"# previous")
        with patch.object(u, "store", side_effect=OSError("disk full")), self.assertRaises(OSError):
            u.local(self.exe, self.home, args())
        self.assertEqual(self.exe.read_bytes(), self.old)
        self.assertEqual(self.helper.read_bytes(), b"# previous")
        u.local(self.exe, self.home, args())
        next(self.exe.parent.glob(".bloodmem-*/bloodmem-update.py")).write_bytes(b"tamper")
        with self.assertRaisesRegex(u.Error, "checksum"):
            u.local(self.exe, self.home, args(rollback=True))
        self.assertEqual(self.exe.read_bytes(), BIN.read_bytes())

    def cloud(self, schema=2):
        env = {
            "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
            "CLOUDFLARE_API_TOKEN": "cloud-secret",
            "BLOODMEM_TOKEN": "b" * 64,
            "BLOODMEM_WORKER": "my-memory",
        }
        self.current = "old"
        self.fail_export = self.split = self.drift = False
        self.changes = []
        self.servers = {"old": ("0.1.0", schema), "new": (VERSION, 2)}
        worker = {
            name: (ROOT / ("" if name == "wrangler.jsonc" else "cloud") / name).read_bytes() for name in u.WORKER
        }
        self.release, self.raw = package(worker, "cloudflare")
        self.bindings = [
            {"name": "MEMORY", "type": "durable_object_namespace", "class_name": "Memory"},
            {"name": "BLOODMEM_PROJECT", "type": "plain_text", "text": "custom"},
            {"name": "BLOODMEM_TOKEN", "type": "secret_text"},
        ]

        def api(url, token=None, data=None, **kw):
            if "github.com/" in url:
                return self.respond(url, token, data, **kw)
            if url == "https://my-memory.test.workers.dev/mcp":
                self.assertEqual(token, env["BLOODMEM_TOKEN"])
                ver, sch = self.servers[self.current]
                if data["method"] == "initialize":
                    return {
                        "result": {
                            "serverInfo": {"name": "bloodmem", "version": ver, "_meta": {"bloodmem/schema": sch}}
                        }
                    }
                if data["method"] == "tools/list":
                    return {"result": {"tools": [{"name": "mem_embed"}] if sch == 2 else []}}
                if data["params"]["name"] == "mem_export" and self.fail_export:
                    return {"result": {"isError": True}}
                return {"result": {"content": [{"text": '{"sessions":null,"observations":[],"prompts":null}'}]}}
            self.assertEqual(token, env["CLOUDFLARE_API_TOKEN"])
            prefix = "https://api.cloudflare.com/client/v4/accounts/" + "a" * 32 + "/workers/"
            self.assertTrue(url.startswith(prefix))
            path = url[len(prefix) :]
            if path == "subdomain":
                result = {"subdomain": "test"}
            elif path == "scripts/my-memory/deployments":
                if data:
                    self.current = data["versions"][0]["version_id"]
                    self.changes.append(self.current)
                result = {
                    "deployments": [
                        {"versions": [{"version_id": self.current, "percentage": 50 if self.split else 100}]}
                    ]
                }
            elif path == "workers/my-memory/versions":
                self.assertTrue(list((self.home / "backups").glob("*/memory.json")))
                self.assertEqual(
                    data["bindings"],
                    [{"name": b["name"], "type": "inherit", "version_id": self.current} for b in self.bindings],
                )
                for mod in data["modules"]:
                    self.assertEqual(u.base64.b64decode(mod["content_base64"]), worker[mod["name"]])
                self.assertNotIn(env["BLOODMEM_TOKEN"], str(data))
                result = {"id": "new"}
            elif path.startswith("workers/my-memory/versions/"):
                result = {
                    "bindings": self.bindings[:-1] if self.drift and path.endswith("/new") else self.bindings
                }
            else:
                self.fail(path)
            return {"success": True, "result": result}

        self.request.side_effect = api
        with patch.dict(os.environ, env):
            return u.Cloud()

    def test_remote_check_without_deployment_credentials(self):
        c = self.cloud()
        with patch.dict(os.environ, {"BLOODMEM_TOKEN": "b" * 64}, clear=True):
            u.Cloud(c.url).change(self.home, args(check=True))
            self.assertIn("Update available", self.output.getvalue())
            self.assertFalse(any("api.cloudflare.com" in call.args[0] for call in self.request.call_args_list[1:]))
            for url in ("http://test/mcp", "https://a@b/mcp", "https://example.com/mcp?token=oops"):
                with self.assertRaises(u.Error):
                    u.Cloud(url)

    def test_cloud_backup_switch_and_compatible_rollback(self):
        c = self.cloud()
        c.change(self.home, args(check=True))
        self.assertEqual(self.changes, [])
        self.assertFalse(list((self.home / "backups").iterdir()))
        c.change(self.home, args())
        c.change(self.home, args(rollback=True))
        self.assertEqual(self.changes, ["new", "old"])
        for f in self.home.rglob("*"):
            if f.is_file():
                self.assertNotIn("cloud-secret", f.read_text())
                self.assertNotIn("b" * 64, f.read_text())

    def test_cloud_refuses_schema_downgrade(self):
        c = self.cloud(schema=1)
        c.change(self.home, args())
        with self.assertRaisesRegex(u.Error, "incompatible"):
            c.change(self.home, args(rollback=True))
        self.assertEqual(self.changes, ["new"])

    def test_cloud_fails_closed_before_deploy(self):
        c = self.cloud()
        for attr in ("split", "fail_export", "drift"):
            setattr(self, attr, True)
            with self.assertRaises(u.Error):
                c.change(self.home, args())
            setattr(self, attr, False)
        self.assertEqual(self.changes, [])


if __name__ == "__main__":
    unittest.main()
