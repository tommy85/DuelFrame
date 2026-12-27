"""Run with Python on any OS. No installer is created."""
import hashlib
import runpy
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


SCRIPT = str(Path(__file__).resolve().parents[1] / "desktop/make_msi.py")
check_server = runpy.run_path(SCRIPT)["check_server"]


class Bundle(unittest.TestCase):
    def test_cli_checks_external_archive_before_creating_the_msi(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            app, server, msi = root / "desktop.zip", root / "server.zip", root / "out.msi"
            entries = {"DuelFrame.exe": b"test", "duelframe/__init__.py": b"", "duelframe/live/press.py": b"old"}
            with zipfile.ZipFile(app, "w") as z:
                for name, body in entries.items():
                    z.writestr("DuelFrame/" + name, body)
                z.writestr("DuelFrame/SHA256SUMS", "".join(
                    f"{hashlib.sha256(body).hexdigest()}  {name}\n" for name, body in entries.items()))
            with zipfile.ZipFile(server, "w") as z:
                z.writestr("duelframe/__init__.py", b"")
                z.writestr("duelframe/live/press.py", b"new")
            args = [SCRIPT, str(app), str(msi), "1.9.7"]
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

    def test_server_and_desktop_runtime_must_match(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            code = {"duelframe/__init__.py": b"", "duelframe/shadow/shadow.py": b"current",
                    "duelframe/md/effects.json": b"{}"}
            for name, data in {**code, "duelframe/live/names.zh.json": b"{}"}.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(data)
            archive = root / "server.zip"
            for prefix in ("", "DuelFrame-Server/"):
                with zipfile.ZipFile(archive, "w") as z:
                    for name, data in {**code, "duelframe/shadow/learn.py": b"server only"}.items():
                        z.writestr(prefix + name, data)
                self.assertEqual(check_server(root, archive), 3)
            (root / "duelframe/shadow/shadow.py").write_bytes(b"stale")
            with self.assertRaisesRegex(ValueError, "shadow.py"):
                check_server(root, archive)
            (root / "duelframe/md/effects.json").unlink()
            with self.assertRaisesRegex(ValueError, "different runtime files"):
                check_server(root, archive)


if __name__ == "__main__":
    unittest.main()
