"""A writer must release a message before a reader opens the file."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from duelframe.live.direct import draw_progress
from duelframe.live.link import Link
from duelframe.shadow.client import OutOfSync


class Publication(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.link = Link(11, "room", "engine", self.root)

    def test_payload_is_not_read_during_its_publication(self):
        with self.link as link:
            message = link.folder / "accepted-75.json"
            with message.open("x") as f:
                f.write('{"seq":')
                f.flush()
                self.assertIsNone(link.read("accepted-75"))
                f.write("75}")
            self.assertIsNone(link.read("accepted-75"))
            message.with_suffix(".ready").touch()
            self.assertEqual(link.read("accepted-75"), {"seq": 75})
            self.assertIsNone(link.read("accepted-75"))
            (link.folder / "incomplete.json").write_text("unfinished")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_intervening_automatic_replies_do_not_reuse_an_accepted_path(self):
        with self.link as link:
            for n,seq in enumerate([2, 7, 19], 1):
                link.send("command", dict(seq=seq))
                self.assertTrue((link.folder / f"command-{n}.ready").is_file())
                link.send(f"accepted-{seq}", dict(seq=seq))
                self.assertEqual(link.read(f"accepted-{seq}"), dict(seq=seq))
                self.assertEqual(link.read("command"), dict(seq=seq))
                self.assertIsNone(link.read("command"))
            self.assertEqual(link.config["channel"], 2)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_reports_are_animation_stages_not_commands(self):
        with self.link as link:
            hand = Mock(counts=Counter())
            link.send("draw-1", dict(phase=1))
            link.send("draw-2", dict(phase=6))
            n = draw_progress(link, hand, 1)
            n = draw_progress(link, hand, n)
            self.assertEqual(draw_progress(link, hand, n), 3)
            self.assertEqual(hand.counts, {"draw animations": 2})
            self.assertFalse(link.commands)
            link.send("draw-3", dict(phase=True))
            with self.assertRaises(OutOfSync):
                draw_progress(link, hand, 3)

    def test_handshake_requires_an_explicit_channel_and_a_local_confirmation(self):
        with self.link as link:
            flag = link.folder / "connected.ready"
            link.send("listening", {k:v for k,v in link.config.items() if k != "channel"})
            with self.assertRaises(RuntimeError):
                link.connect(lambda: None)
            self.assertFalse(flag.exists())
            link.send("listening", link.config)
            link.connect(lambda: None)
            self.assertTrue(flag.is_file())
        self.assertFalse(link.folder.exists())

    def test_cleanup_does_not_replace_the_primary_exception(self):
        from unittest.mock import patch
        with self.assertRaisesRegex(InterruptedError, "operator"):
            with patch.object(Path, "rename", side_effect=PermissionError("locked")):
                with self.link:
                    raise InterruptedError("operator")
