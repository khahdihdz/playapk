#!/usr/bin/env python3
"""Test PlayAPK: mock goopdl, khong goi mang/dispenser that."""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("playapk", ROOT / "playapk.py")
playapk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(playapk)


class FakeDetails:
    def __init__(self, package):
        self.package = package
        self.title = "Ứng dụng mẫu"
        self.developer = "Nhà phát triển mẫu"
        self.version_string = "1.2.3"
        self.version_code = 123
        self.rating = 4.5
        self.downloads = "1.000.000+"
        self.play_url = "https://play.google.com/store/apps/details?id=" + package


class FakeResult:
    def __init__(self, files):
        self.version_string = "1.2.3"
        self.files = files


class FakeClient:
    """Gia lap goopdl.Client: search/details/download, khong mang."""

    def __init__(self, fail_with=None):
        self.fail_with = fail_with
        self.downloaded = []

    def search(self, query, limit=20):
        return [
            {"package": "com.example.alpha", "title": "Alpha App", "creator": "Alpha Dev"},
            {"package": "com.example.beta", "title": "Beta App", "creator": "Beta Dev"},
        ][:limit]

    def details(self, package):
        return FakeDetails(package)

    def download(self, package, output, splits=True, extras=True,
                 on_progress=None, max_concurrent=2):
        if self.fail_with:
            raise Exception(self.fail_with)
        self.downloaded.append(package)
        folder = Path(output)
        folder.mkdir(parents=True, exist_ok=True)
        names = ["%s-123.apk" % package]
        if splits:
            names.append("%s-123-config.arm64_v8a.apk" % package)
        if extras:
            names.append("main.123.%s.obb" % package)
        files = []
        for name in names:
            path = folder / name
            path.write_bytes(b"fake-content-" + name.encode())
            if on_progress:
                on_progress(name, path.stat().st_size, path.stat().st_size)
            files.append(str(path))
        return FakeResult(files)


def make_cfg(tmp):
    cfg = playapk.default_config()
    cfg["DOWNLOAD_DIR"] = str(Path(tmp) / "downloads")
    cfg["ARCH"] = "arm64"
    cfg["COUNTRY"] = "VN"
    cfg["LOCALE"] = "vi"
    return cfg


class ParsePackageTest(unittest.TestCase):
    def test_plain_package(self):
        self.assertEqual(playapk.parse_package("com.zing.zalo"), "com.zing.zalo")

    def test_play_link(self):
        self.assertEqual(
            playapk.parse_package(
                "https://play.google.com/store/apps/details?id=com.zing.zalo&hl=vi"),
            "com.zing.zalo")

    def test_play_link_no_scheme(self):
        self.assertEqual(
            playapk.parse_package("play.google.com/store/apps/details?id=com.example.app"),
            "com.example.app")

    def test_invalid(self):
        for bad in ("", "zalo", "com..zalo", "https://play.google.com/store/apps/details"):
            with self.assertRaises(ValueError):
                playapk.parse_package(bad)

    def test_sanitize_filename(self):
        self.assertEqual(playapk.sanitize_filename("com.a/b:c d"), "com.a_b_c_d")
        self.assertEqual(playapk.sanitize_filename("///"), "app")


class ConfigHistoryTest(unittest.TestCase):
    def test_config_special_chars_not_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_file = Path(tmp) / "config"
            weird = "/tmp/thu muc;$(touch pwned)`id`"
            cfg_file.write_text(
                "DOWNLOAD_DIR=%s\nARCH=armv7\nCOUNTRY=us\nCONCURRENT=99\n" % weird,
                encoding="utf-8")
            cfg = playapk.load_config(cfg_file)
            self.assertEqual(cfg["DOWNLOAD_DIR"], weird)
            self.assertEqual(cfg["ARCH"], "armv7")
            self.assertEqual(cfg["COUNTRY"], "US")
            self.assertEqual(cfg["CONCURRENT"], "3")

    def test_history_add_delete_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history.tsv"
            with mock.patch.dict(os.environ, {"PLAYAPK_HISTORY": str(hist)}):
                playapk.append_history({"time": "t1", "package": "com.a.b",
                                        "title": "A\tB", "version": "1",
                                        "size": "10", "path": "/tmp/a"})
                playapk.append_history({"time": "t2", "package": "com.c.d",
                                        "title": "C", "version": "2",
                                        "size": "20", "path": "/tmp/c"})
                rows = playapk.read_history()
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0]["title"], "A B")
                self.assertEqual(playapk.main(["history", "--delete", "1"]), 0)
                rows = playapk.read_history()
                self.assertEqual([r["package"] for r in rows], ["com.c.d"])
                self.assertEqual(playapk.main(["history", "--clear", "--yes"]), 0)
                self.assertEqual(playapk.read_history(), [])


class DownloadTest(unittest.TestCase):
    def test_download_multi_file_manifest_sha_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history.tsv"
            cfg = make_cfg(tmp)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"PLAYAPK_HISTORY": str(hist)}), \
                    redirect_stdout(out):
                result = playapk.download_one(
                    "com.example.app", cfg["DOWNLOAD_DIR"], cfg, client=FakeClient())
            folder = Path(result["folder"])
            self.assertEqual(len(result["files"]), 3)
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["package"], "com.example.app")
            self.assertEqual(manifest["version"], "1.2.3")
            for info in manifest["files"]:
                data = (folder / info["name"]).read_bytes()
                self.assertEqual(info["size"], len(data))
                self.assertEqual(info["sha256"], hashlib.sha256(data).hexdigest())
            rows = playapk.read_history(hist)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["package"], "com.example.app")
            text = out.getvalue()
            self.assertIn("Tải thành công", text)
            self.assertIn("SAI", text)
            self.assertIn("Android/obb/com.example.app/", text)

    def test_paid_app_error_mapped_vietnamese(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp)
            client = FakeClient(fail_with="App not purchased, payment required")
            with self.assertRaises(playapk.PlayAPKError) as ctx:
                playapk.download_one("com.example.paid", cfg["DOWNLOAD_DIR"], cfg,
                                     client=client)
            self.assertIn("trả phí", str(ctx.exception))
            self.assertNotIn("Traceback", str(ctx.exception))

    def test_error_mapping_rate_limit_and_region(self):
        self.assertIn("429", playapk.map_error(Exception("HTTP 429 rate limit")))
        self.assertIn("quốc gia", playapk.map_error(
            Exception("not available in your country")))

    def test_search_pick_number_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history.tsv"
            cfg = make_cfg(tmp)
            client = FakeClient()
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"PLAYAPK_HISTORY": str(hist)}), \
                    mock.patch("builtins.input", return_value="2"), \
                    redirect_stdout(out):
                result = playapk.do_search("beta", cfg, client=client, pick=True)
            self.assertEqual(client.downloaded, ["com.example.beta"])
            self.assertEqual(result["package"], "com.example.beta")
            self.assertIn("Beta App", out.getvalue())

    def test_info_vietnamese(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(tmp)
            out = io.StringIO()
            with redirect_stdout(out):
                playapk.do_info("com.example.app", cfg, client=FakeClient())
            text = out.getvalue()
            self.assertIn("Tên app: Ứng dụng mẫu", text)
            self.assertIn("Version code: 123", text)


class ShellTest(unittest.TestCase):
    def run_cmd(self, cmd, env, input_text=None):
        return subprocess.run(cmd, env=env, input=input_text, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=120)

    def base_env(self, tmp):
        env = dict(os.environ)
        env["HOME"] = str(Path(tmp) / "home")
        env["PLAYAPK_CONFIG_DIR"] = str(Path(tmp) / "home" / ".config" / "playapk")
        env["PLAYAPK_DATA_DIR"] = str(Path(tmp) / "home" / ".local" / "share" / "playapk")
        env["PLAYAPK_CACHE_DIR"] = str(Path(tmp) / "home" / ".cache" / "playapk")
        env["PLAYAPK_SKIP_PIP"] = "1"
        Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
        return env

    def test_bash_syntax_and_version_help(self):
        for script in ("playapk.sh", "install.sh"):
            proc = subprocess.run(["bash", "-n", str(ROOT / script)],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            env = self.base_env(tmp)
            proc = self.run_cmd(["bash", str(ROOT / "playapk.sh"), "--version"], env)
            self.assertIn("PlayAPK 1.0.0", proc.stdout)
            proc = self.run_cmd(["bash", str(ROOT / "playapk.sh"), "--help"], env)
            self.assertIn("playapk download", proc.stdout)

    def test_menu_shows_and_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self.base_env(tmp)
            proc = self.run_cmd(["bash", str(ROOT / "playapk.sh")], env,
                                input_text="9\n\n0\n")
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("Tìm app theo tên", proc.stdout)
            self.assertIn("Giới hạn", proc.stdout)

    def test_install_and_uninstall_fake_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self.base_env(tmp)
            prefix = Path(tmp) / "prefix"
            (prefix / "bin").mkdir(parents=True)
            env["PREFIX"] = str(prefix)
            env["PLAYAPK_SOURCE_DIR"] = str(ROOT)
            proc = self.run_cmd(["bash", str(ROOT / "install.sh")], env)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            installed = prefix / "bin" / "playapk"
            self.assertTrue(installed.is_file())
            self.assertTrue(os.access(installed, os.X_OK))
            helper = Path(env["PLAYAPK_DATA_DIR"]) / "playapk.py"
            self.assertTrue(helper.is_file())
            # Giu cau hinh/lich su khi cai lai.
            cfg = Path(env["PLAYAPK_CONFIG_DIR"]) / "config"
            cfg.write_text("COUNTRY=US\n", encoding="utf-8")
            proc = self.run_cmd(["bash", str(ROOT / "install.sh")], env)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(cfg.read_text(encoding="utf-8"), "COUNTRY=US\n")
            proc = self.run_cmd([str(installed), "--version"], env)
            self.assertIn("PlayAPK 1.0.0", proc.stdout)
            proc = self.run_cmd([str(installed), "uninstall", "--yes", "--purge"], env)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertFalse(installed.exists())
            self.assertFalse(helper.exists())
            self.assertFalse(cfg.exists())


class SelfUpdateTest(unittest.TestCase):
    def serve(self, directory):
        handler = lambda *a, **kw: SimpleHTTPRequestHandler(  # noqa: E731
            *a, directory=str(directory), **kw)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, "http://127.0.0.1:%d" % server.server_address[1]

    def prepare(self, tmp, remote_version, broken=False):
        remote = Path(tmp) / "remote"
        remote.mkdir()
        (remote / "VERSION").write_text(remote_version + "\n", encoding="utf-8")
        sh = (ROOT / "playapk.sh").read_text(encoding="utf-8")
        sh = sh.replace('APP_VERSION="1.0.0"', 'APP_VERSION="%s"' % remote_version)
        if broken:
            sh += "\nif then fi (\n"
        (remote / "playapk.sh").write_text(sh, encoding="utf-8")
        shutil.copy(ROOT / "playapk.py", remote / "playapk.py")

        home = Path(tmp) / "home"
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        installed = bin_dir / "playapk"
        shutil.copy(ROOT / "playapk.sh", installed)
        installed.chmod(0o755)
        env = dict(os.environ)
        env["HOME"] = str(home)
        env["PLAYAPK_CONFIG_DIR"] = str(home / ".config" / "playapk")
        env["PLAYAPK_DATA_DIR"] = str(home / ".local" / "share" / "playapk")
        env["PLAYAPK_CACHE_DIR"] = str(home / ".cache" / "playapk")
        env["PLAYAPK_SKIP_PIP"] = "1"
        home.mkdir(parents=True, exist_ok=True)
        return remote, installed, env

    def run_update(self, installed, env, base):
        env = dict(env)
        env["PLAYAPK_RAW_BASE"] = base
        return subprocess.run([str(installed), "update"], env=env, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=120)

    def test_update_to_newer(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, installed, env = self.prepare(tmp, "1.0.1")
            server, base = self.serve(remote)
            try:
                proc = self.run_update(installed, env, base)
            finally:
                server.shutdown()
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("Đã cập nhật PlayAPK lên bản 1.0.1", proc.stdout)
            proc = subprocess.run([str(installed), "--version"], env=env, text=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertIn("PlayAPK 1.0.1", proc.stdout)
            helper = Path(env["PLAYAPK_DATA_DIR"]) / "playapk.py"
            self.assertTrue(helper.is_file())
            backups = list(Path(env["PLAYAPK_CACHE_DIR"]).glob("*.bak"))
            self.assertTrue(backups)

    def test_no_downgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, installed, env = self.prepare(tmp, "0.9.0")
            server, base = self.serve(remote)
            try:
                proc = self.run_update(installed, env, base)
            finally:
                server.shutdown()
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("không hạ cấp", proc.stdout)
            self.assertIn('APP_VERSION="1.0.0"',
                          installed.read_text(encoding="utf-8"))

    def test_broken_update_keeps_old(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, installed, env = self.prepare(tmp, "1.0.2", broken=True)
            server, base = self.serve(remote)
            try:
                proc = self.run_update(installed, env, base)
            finally:
                server.shutdown()
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertIn("giữ nguyên bản cũ", proc.stdout)
            self.assertIn('APP_VERSION="1.0.0"',
                          installed.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
