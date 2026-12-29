"""Local deployment uses only our own package, backups and explicit requests."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from duelframe.windows import plugin as mod


class PluginSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.game = root / "game with spaces"
        self.app = root / "DuelFrame"
        self.store = root / "settings"
        self.client = self.game / "masterduel.exe"
        self.loader = self.game / "MelonLoader/net6/MelonLoader.dll"
        self.rules = self.game / "masterduel_Data/Plugins/x86_64/duel.dll"
        self.module = self.game / "GameAssembly.dll"
        for item in (self.client, self.module, self.rules, self.loader):
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(item.name.encode())
        self.subject = mod.Deployment(self.game, self.app, self.store)
        self.mods = self.subject.mods
        self.target = self.subject.output
        self.prepare(b"MZ-v1")
        for setting in (patch.object(mod, "running", return_value=False),
                        patch.object(mod, "SUPPORTED_LAYOUTS", {mod.digest(self.module)}),
                        patch.object(mod, "DLL_SHA256", mod.digest(self.rules))):
            setting.start()
            self.addCleanup(setting.stop)

    def prepare(self, payload):
        output = self.app / "Mods" / mod.PLUGIN
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(payload)
        entry = sha256(payload).hexdigest() + "  Mods/" + mod.PLUGIN
        (self.app / "SHA256SUMS").write_text(entry + "\n", "utf8")

    def test_checks_never_install_or_update(self):
        self.assertEqual(self.subject.run("check"), "ready")
        self.assertFalse(self.mods.exists())
        self.assertFalse(self.store.exists())
        self.assertEqual(self.subject.run("install"), "installed")
        self.assertEqual(self.subject.run("check"), "present")
        self.prepare(b"MZ-v2")
        self.assertEqual(self.subject.run("check"), "repair")
        self.assertEqual(self.target.read_bytes(), b"MZ-v1")
        self.subject.run("install")
        self.assertEqual(self.target.read_bytes(), b"MZ-v2")
        self.target.unlink()
        self.assertEqual(self.subject.run("check"), "repair")
        self.subject.run("install")
        self.assertEqual(self.target.read_bytes(), b"MZ-v2")
        self.assertEqual(self.subject.run("remove"), "removed")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.subject.run("remove"), "absent")

    def test_requires_separate_confirmation_to_pause_old_plugins(self):
        self.mods.mkdir()
        extra = self.mods / "unrelated.dll"
        extra.write_bytes(b"existing")
        old = [self.mods / name for name in mod.LEGACY]
        for f in old:
            f.write_bytes(f.name.encode())
        with self.assertRaisesRegex(mod.Unavailable, "legacy"):
            self.subject.run("install")
        self.assertTrue(all(f.exists() for f in old))
        self.subject.run("install", pause=True)
        self.assertFalse(any(f.exists() for f in old))
        self.assertEqual(self.subject.run("check"), "present")
        self.subject.run("install")
        self.subject.run("remove")
        for f in old:
            self.assertEqual(f.read_bytes(), f.name.encode())
        self.assertEqual(extra.read_bytes(), b"existing")
        self.assertTrue(self.loader.is_file())

    def test_foreign_or_modified_plugin_is_never_overwritten_or_removed(self):
        self.mods.mkdir()
        for created in (False, True):
            if created:
                self.subject.run("install")
            self.target.write_bytes(b"not our DLL")
            for action in ("check", "install", "remove"):
                with self.assertRaisesRegex(mod.Unavailable, "foreign"):
                    self.subject.run(action)
            self.assertEqual(self.target.read_bytes(), b"not our DLL")
            self.target.unlink()

    def test_running_or_just_started_game_blocks_changes(self):
        with patch.object(mod, "running", side_effect=[False, True]):
            with self.assertRaisesRegex(mod.Unavailable, "running"):
                self.subject.run("install")
        self.assertFalse(self.mods.exists())
        self.subject.run("install")
        with patch.object(mod, "running", side_effect=[False, True]):
            with self.assertRaisesRegex(mod.Unavailable, "running"):
                self.subject.run("remove")
        self.assertTrue(self.target.exists())
        with patch.object(mod, "running", return_value=True):
            self.assertEqual(self.subject.run("check"), "present")
            with self.assertRaisesRegex(mod.Unavailable, "running"):
                self.subject.run("remove")
        self.assertTrue(self.target.is_file())

    def test_concurrent_replacement_during_process_check_is_not_deleted(self):
        self.subject.run("install")
        for file in (self.target, self.subject.receipt):
            before = file.read_bytes()
            calls = iter((False, True))

            def changed():
                if next(calls):
                    file.write_bytes(b"other tool")
                return False

            with patch.object(mod, "running", side_effect=changed):
                with self.assertRaisesRegex(mod.Unavailable, "changed"):
                    self.subject.run("remove")
            self.assertEqual(file.read_bytes(), b"other tool")
            file.write_bytes(before)
        self.assertTrue(self.target.is_file())

    def test_unsupported_update_does_not_prevent_removal(self):
        self.subject.run("install")
        self.module.write_bytes(b"new game")
        for action in ("check", "install"):
            with self.assertRaisesRegex(mod.Unavailable, "unsupported"):
                self.subject.run(action)
        self.loader.unlink()
        (self.app / "SHA256SUMS").unlink()
        self.assertEqual(self.subject.run("remove"), "removed")

    def test_loader_is_a_separate_prerequisite_and_never_installed_silently(self):
        self.loader.unlink()
        self.assertEqual(self.subject.run("check"), "loader")
        self.assertFalse(self.mods.exists())
        self.assertEqual(self.subject.run("install"), "needs-loader")
        self.assertEqual(self.subject.run("check"), "needs-loader")
        self.assertFalse(self.loader.exists())
        self.assertTrue(self.target.is_file())
        self.loader.write_bytes(b"loader")
        self.assertEqual(self.subject.run("check"), "present")

    def test_corrupt_package_fails_before_modification(self):
        (self.app / "Mods" / mod.PLUGIN).write_bytes(b"MZ-other")
        with self.assertRaisesRegex(mod.Unavailable, "bundle"):
            self.subject.run("install")
        self.assertFalse(self.mods.exists())

    def test_corrupt_receipt_does_not_grant_control_of_another_file(self):
        self.subject.run("install")
        receipt = self.subject.receipt
        data = json.loads(receipt.read_bytes())
        data["paused"] = {"../masterduel.exe": mod.digest(self.client)}
        receipt.write_text(json.dumps(data))
        with self.assertRaisesRegex(mod.Unavailable, "receipt"):
            self.subject.run("remove")
        self.assertTrue(self.client.exists())
        self.assertTrue(self.target.exists())

    def test_existing_backup_is_never_overwritten(self):
        self.mods.mkdir()
        backup = self.mods / (mod.LEGACY[0] + mod.DISABLED)
        backup.write_bytes(b"private")
        with self.assertRaisesRegex(mod.Unavailable, "conflict"):
            self.subject.run("install", pause=True)
        self.assertEqual(backup.read_bytes(), b"private")
        self.assertFalse(self.target.exists())

    def test_interrupted_write_restores_legacy_and_can_be_retried(self):
        self.mods.mkdir()
        old = self.mods / mod.LEGACY[0]
        old.write_bytes(b"legacy")
        write = mod.write_file

        def interrupt(file, *args):
            if file == self.target:
                raise OSError("interrupted")
            return write(file, *args)

        for _ in range(2):
            with patch.object(mod, "write_file", side_effect=interrupt):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    self.subject.run("install", pause=True)
            self.assertEqual(old.read_bytes(), b"legacy")
            self.assertFalse(self.target.exists())
            for action in ("check", "install"):
                with self.assertRaisesRegex(mod.Unavailable, "legacy"):
                    self.subject.run(action)
        self.subject.run("install", pause=True)
        self.subject.run("remove")
        self.assertEqual(old.read_bytes(), b"legacy")

    def test_junction_or_symlink_is_not_a_mods_directory(self):
        external = self.app / "empty"
        external.mkdir()
        try:
            self.mods.symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("This Windows user cannot create symbolic links")
        with self.assertRaisesRegex(mod.Unavailable, "path"):
            self.subject.run("install")
        self.assertEqual(list(external.iterdir()), [])

    def test_manual_replacement_of_legacy_files_prevents_uninstall(self):
        self.mods.mkdir()
        previous = self.mods / mod.LEGACY[0]
        previous.write_bytes(b"legacy")
        self.subject.run("install", pause=True)
        previous.write_bytes(b"other")
        with self.assertRaisesRegex(mod.Unavailable, "conflict"):
            self.subject.run("remove")
        self.assertEqual(previous.read_bytes(), b"other")
        self.assertTrue(self.target.is_file())
