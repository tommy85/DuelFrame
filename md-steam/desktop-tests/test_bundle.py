"""Run with Python on any OS. No installer is created."""
import hashlib
import runpy
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


SCRIPT = str(Path(__file__).resolve().parents[1] / "desktop/make_msi.py")
tools = runpy.run_path(SCRIPT)
check_server = tools["check_server"]


class Bundle(unittest.TestCase):
    def test_display_table_is_limited_to_names_for_supported_prints(self):
        build = runpy.run_path(str(Path(SCRIPT).with_name("package.py")))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cards.cdb"
            db = sqlite3.connect(path)
            try:
                db.execute("create table texts(id int, name text, desc text)")
                db.executemany("insert into texts values(?,?,?)", [
                    (12,"Title","effect text"),(30," Other ","extra"), (50,"   ","blank"),
                    (52,"unrelated","not mapped")])
                db.commit()
            finally:
                db.close()
            data = {"md": [[101,13],[102,30],[103,50]], "artworks": [[13,12]]}
            self.assertEqual(build["card_labels"](path,data), {12:"Title", 30:"Other"})

    def test_cli_checks_external_archive_before_creating_the_msi(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            app, server, msi = root / "desktop.zip", root / "server.zip", root / "out.msi"
            entries = {name: b"test" for name in tools["REQUIRED"]}
            entries.update({"duelframe/__init__.py": b"", "duelframe/live/press.py": b"old"})
            with zipfile.ZipFile(app, "w") as z:
                for name, body in entries.items():
                    z.writestr("DuelFrame/" + name, body)
                z.writestr("DuelFrame/SHA256SUMS", "".join(
                    f"{hashlib.sha256(body).hexdigest()}  {name}\n" for name, body in entries.items()))
            with zipfile.ZipFile(server, "w") as z:
                for name, body in entries.items():
                    if name.startswith("duelframe/"):
                        z.writestr(name, b"new" if name.endswith("/press.py") else body)
            args = [SCRIPT, str(app), str(msi), "1.9.10"]
            api = mock.Mock(Win64=True)
            api.init_database.side_effect = RuntimeError("reached installer creation")
            with mock.patch.dict(sys.modules, msilib=api):
                with mock.patch.object(sys, "argv", [*args, "--server", str(server)]):
                    with self.assertRaisesRegex(ValueError, "press.py"):
                        runpy.run_path(SCRIPT, run_name="__main__")
                api.init_database.assert_not_called()
                self.assertFalse(msi.exists())
                with mock.patch.object(sys, "argv", args):
                    with self.assertRaisesRegex(RuntimeError, "reached installer creation"):
                        runpy.run_path(SCRIPT, run_name="__main__")
                api.init_database.assert_called_once()

    def test_even_a_matching_manifest_cannot_omit_the_reader_or_runtime(self):
        for removed in ("DuelFrame.Reader.exe", "duelframe/windows/LICENSE", "python/python312.dll",
                        "duelframe/windows/locales/zh.json"):
            with self.subTest(name=removed), tempfile.TemporaryDirectory() as path:
                root = Path(path)
                file = root / "broken.zip"
                with zipfile.ZipFile(file, "w") as z:
                    listing = []
                    for name in tools["REQUIRED"] - {removed}:
                        z.writestr("DuelFrame/" + name, b"test")
                        listing.append(hashlib.sha256(b"test").hexdigest() + "  " + name)
                    z.writestr("DuelFrame/SHA256SUMS", "\n".join(listing))
                with self.assertRaisesRegex(ValueError, "missing client dependencies"):
                    tools["unpack"](file, root)

    def test_server_and_desktop_runtime_must_match(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            code = {"duelframe/__init__.py": b"", "duelframe/shadow/shadow.py": b"current",
                    "duelframe/md/effects.json": b"{}", "duelframe/windows/locales/en.json": b"{}"}
            for name, data in {**code, "duelframe/live/names.zh.json": b"{}"}.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(data)
            archive = root / "server.zip"
            for prefix in ("", "DuelFrame-Server/"):
                with zipfile.ZipFile(archive, "w") as z:
                    for name, data in {**code, "duelframe/shadow/learn.py": b"server only"}.items():
                        z.writestr(prefix + name, data)
                self.assertEqual(check_server(root, archive), 4)
            (root / "duelframe/shadow/shadow.py").write_bytes(b"stale")
            with self.assertRaisesRegex(ValueError, "shadow.py"):
                check_server(root, archive)
            (root / "duelframe/md/effects.json").unlink()
            with self.assertRaisesRegex(ValueError, "different runtime files"):
                check_server(root, archive)


if __name__ == "__main__":
    unittest.main()
