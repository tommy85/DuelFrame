"""Import into the already open draft without selecting a deck by name."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock

from duelframe.live.decks import Draft, Editor, EditorChanged, confirm_button, contents, deck_manager, encode, live_cards, sections
from duelframe.windows.il2cpp import OwnedRef
from duelframe.windows.reader import MasterDuelReader


class CurrentEditor(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.folder = Path(workspace.name)
        self.manager = m = Mock()
        self.log = []
        self.editor = Editor(m, self.folder, lambda event, **meta: self.log.append((event, meta)))
        self.names = list(self.editor.cards.md)[:3]
        first, second, third = self.names
        self.proposed = encode([second, third], [])
        self.editor.plan = Mock(return_value=(self.proposed, {}))
        self.editor.context = Mock(return_value=(None, {}))
        self.ui = Record(pid=123, connected=True, top_view="DeckEditViewController2", dialog_stack=[], in_duel=False)
        m.actuator.read_ui.return_value = self.ui
        self.state = Record(ok=True, deck_id=24, in_editor=True, deck_name="old", regulation_id=1,
                            main_count=1, main_cards=[Record(cid=first, count=1)], extra_count=0, extra_cards=[],
                            audit=Record(is_legal=True))
        m.get_editor_state.return_value = self.state
        self.saved = {24: ([second], [])}
        m._read_deck_list_cache.return_value = self.saved
        self.summary = Record(connected=True, pid=123, error="", deck_max=2, deck_count=2,
                              decks=[Record(deck_id=n, name="old") for n in (3, 24)])
        m.get_account_summary.return_value = self.summary
        self.writes = []

        def act(action, **kwargs):
            self.writes.append(action)
            if action == "rename_deck":
                self.state.deck_name = kwargs["name"]
            elif action == "reset_deck":
                self.state.main_count, self.state.main_cards = 0, []
            elif action == "sync_deck":
                self.state.main_count = 2
                self.state.main_cards = [Record(cid=c, count=1) for c in (second, third)]
            elif action == "save":
                slot = self.state.deck_id or 37
                self.summary.decks = [d for d in self.summary.decks if d.deck_id != slot]
                self.summary.decks.append(Record(deck_id=slot, name="edited"))
                self.summary.deck_count = len(self.summary.decks)
                self.saved[slot] = ([second, third], [])
            return Record(ok=True, dry_run=False)
        m.edit_action.side_effect = act

    def test_no_slot_lookup_even_when_two_decks_share_a_name(self):
        target, stamp = self.editor.current(self.proposed, announce=True)
        self.assertEqual((target.deck_id, self.log[-1][1]["slot"]), (24, 24))
        self.assertEqual(self.writes, [])
        self.assertEqual(self.editor.import_deck(None, "edited", current=True, expected=stamp), 24)
        self.assertEqual(self.log[-1][0], "verified")
        self.assertEqual(self.writes, ["rename_deck", "reset_deck", "sync_deck", "save"])
        backup, = (self.folder / "backups").iterdir()
        self.assertTrue((backup / "original.ydk").is_file())
        self.assertTrue((backup / "saved.ydk").is_file())
        self.assertNotEqual((backup / "original.ydk").read_bytes(), (backup / "saved.ydk").read_bytes())

    def prepare_repeat(self):
        ids = self.proposed["m"]["ids"]
        self.state.main_cards = [Record(cid=mid, count=1) for mid in ids]
        self.state.main_count = len(ids)
        self.state.deck_name = self.summary.decks[1].name = "edited"
        self.editor.goal = Counter(zip(ids, [1, 2]))
        self.manager.active_prints.return_value = self.editor.goal
        self.saved[24] = (ids[::-1], [])
        self.meta = dict(deck_id=24, name="edited", regulation_id=1)
        self.record = dict(m=dict(ids=ids[::-1], r=[2, 1]), e=dict(ids=[], r=[]))
        self.data = {"Deck": {"list": {"24": self.meta}}, "DeckList": {"24": self.record}}
        self.editor.context.return_value = (None, self.data)

    def test_repeat_import_verifies_both_copies_without_a_save_receipt(self):
        self.prepare_repeat()
        _, stamp = self.editor.current(self.proposed)
        self.assertEqual(self.editor.import_deck(None, "edited", current=True, expected=stamp), 24)
        self.assertEqual(self.writes, [])
        self.assertTrue(self.log[-1][1]["unchanged"])
        self.assertTrue((self.folder / (self.log[-1][1]["key"] + ".json")).is_file())

    def test_existing_deck_by_id_can_also_match_without_a_write(self):
        self.prepare_repeat()
        self.manager.reader._pid = 123
        self.assertEqual(self.editor.import_deck(None, "edited", replace="24"), 24)
        self.assertFalse(self.writes)
        self.assertTrue(self.log[-1][1]["unchanged"])

    def test_saved_deck_must_match_the_open_editor_before_skipping_writes(self):
        self.prepare_repeat()
        goal = self.editor.goal
        for attr, key, bad in [(self.meta, "regulation_id", 2), (self.meta, "regulation_id", True),
                               (self.meta, "name", "other"),
                               (self.meta, "deck_id", 3), (self.record["m"], "r", [1, 2]),
                               (self.saved, 24, ([self.names[1]], [self.names[2]]))]:
            old = attr[key]
            attr[key] = bad
            with self.subTest(key=key):
                self.assertFalse(self.editor._already_stored(self.state, "edited", self.proposed, {24: "edited"}))
            attr[key] = old
        self.manager.active_prints.return_value = Counter(zip(self.names[1:], [1, 1]))
        self.assertNotEqual(self.manager.active_prints.return_value, goal)
        self.assertFalse(self.editor._already_stored(self.state, "edited", self.proposed, {24: "edited"}))

    def test_draft_matches_but_saved_card_differs_requires_a_real_save(self):
        self.prepare_repeat()
        self.saved[24] = ([self.names[1]], [])
        self.assertEqual(self.editor.import_deck(None, "edited", current=True), 24)
        self.assertEqual(self.writes, ["sync_deck", "save"])
        self.assertFalse(self.log[-1][1]["unchanged"])

    def test_saved_finish_change_before_repeat_verification_is_rejected(self):
        self.prepare_repeat()
        def summary(*, pid):
            if self.manager.get_account_summary.call_count == 2:
                self.record["m"]["r"] = [1, 1]
            return self.summary
        self.manager.get_account_summary.side_effect = summary
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True)
        self.assertFalse(self.writes)
        self.assertNotIn("verified", [event for event, _ in self.log])

    def test_only_the_live_finish_changes_while_rereading_the_summary(self):
        self.prepare_repeat()
        def summary(*, pid):
            if self.manager.get_account_summary.call_count == 2:
                self.manager.active_prints.return_value = Counter(zip(self.names[1:], [1, 1]))
            return self.summary
        self.manager.get_account_summary.side_effect = summary
        with self.assertRaisesRegex(EditorChanged, "draft finish"):
            self.editor.import_deck(None, "edited", current=True)
        self.assertFalse(self.writes)
        self.assertNotIn("verified", [event for event, _ in self.log])

    def test_unsaved_draft_is_verified_under_its_assigned_id(self):
        self.state.deck_id = 0
        self.summary.deck_max = 3
        self.assertEqual(self.editor.import_deck(None, "edited", current=True), 37)
        self.assertNotIn("create_deck", self.writes)
        self.assertNotIn("open_deck", self.writes)

    def test_changed_draft_game_or_file_cannot_redirect_a_confirmation(self):
        _, stamp = self.editor.current(self.proposed)
        for obj, name, changed in [(self.ui, "pid", 124), (self.state, "deck_id", 3),
                                   (self.ui, "top_view", "RoomViewController"), (self.ui, "dialog_stack", ["Dialog"]),
                                   (self.state, "deck_name", "another"), (self.state, "regulation_id", 8),
                                   (self.state.main_cards[0], "cid", self.names[-1]), (self.state, "ok", False)]:
            previous = getattr(obj, name)
            setattr(obj, name, changed)
            with self.subTest(name=name), self.assertRaises(EditorChanged):
                self.editor.import_deck(None, "edited", current=True, expected=stamp)
            setattr(obj, name, previous)
        self.proposed["m"]["ids"].pop()
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True, expected=stamp)
        self.assertEqual(self.writes, [])

    def test_current_never_falls_back_to_creating_or_replacing_another_slot(self):
        with self.assertRaises(ValueError):
            self.editor.import_deck(None, "edited", replace="old", current=True)
        self.state.deck_id = 0
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True)
        self.assertEqual(self.writes, [])

    def test_a_missing_saved_id_does_not_mean_new_draft(self):
        self.state.deck_id = 99
        self.summary.deck_max = 3
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True)
        self.assertEqual(self.writes, [])

    def test_ambiguous_new_slot_at_save_does_not_count_as_a_verified_import(self):
        self.state.deck_id, self.summary.deck_max = 0, 4
        saved = self.manager.edit_action.side_effect
        def changed(action, **kwargs):
            out = saved(action, **kwargs)
            if action == "save":
                self.summary.decks.append(Record(deck_id=38, name="different"))
                self.summary.deck_count += 1
            return out
        self.manager.edit_action.side_effect = changed
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True)
        self.assertNotIn("verified", [event for event, _ in self.log])

    def test_only_complete_card_arrays_count_as_ready(self):
        def ref(**values):
            node = OwnedRef(None, 1, 0)
            node.try_get = values.get
            return node
        def group(n, values):
            g = ref(_size=n, _items=ref())
            g.as_list = lambda limit: values
            return g
        empty = group(0, [])
        self.assertEqual(live_cards(ref(mainCardDataList=empty, extraCardDataList=empty)), ([], []))
        with self.assertRaises(EditorChanged):
            live_cards(ref(mainCardDataList=empty, extraCardDataList=empty, isLoading=True))
        for invalid in (None, ref(_size=0), group(1, []), group(1, [ref()]), group(1, [ref(CardID=0)])):
            with self.assertRaises(EditorChanged):
                live_cards(ref(mainCardDataList=empty, extraCardDataList=invalid))

    def test_real_input_must_still_belong_to_the_confirmed_draft(self):
        draft = Draft(123, self.state, "edited", self.proposed)
        original = sections(contents(self.state))
        for phase in ("rename_deck", "reset_deck", "sync_deck", "save"):
            draft.action = phase
            cards = draft.goal if phase == "save" else original
            draft.check(123, 24, 1, "edited", cards)
            for other in ((234, 24, 1, "edited"), (123, 3, 1, "edited"), (123, 24, 2, "edited"),
                          (123, 24, 1, "unrelated")):
                with self.assertRaises(EditorChanged):
                    draft.check(*other, cards)
            with self.assertRaises(EditorChanged):
                draft.check(123, 24, 1, "edited", ((321987,), ()))

    def test_no_rebind_or_saved_result_from_a_different_client(self):
        reader = MasterDuelReader.__new__(MasterDuelReader)
        reader.editor_pid = 123
        self.assertFalse(reader.ensure_connected(124)[0])
        other = Record(**dict(vars(self.summary), pid=124))
        self.manager.get_account_summary.side_effect = [self.summary, other]
        with self.assertRaises(EditorChanged):
            self.editor.import_deck(None, "edited", current=True)
        self.assertNotIn("verified", [event for event, _ in self.log])

    def test_only_buttons_on_an_identified_deck_dialog_are_allowed(self):
        button = Record(match_label="Yes", texts=["Yes"], btn_ptr=65)
        ui = Record(connected=True, dialog_stack=["Confirmation"], in_duel=False, buttons=[button],
                    dialog_texts=["Remove all cards from this deck?", "Yes"])
        self.assertTrue(confirm_button(ui, "reset_deck", 65))
        self.assertFalse(confirm_button(ui, "save", 65))
        self.assertFalse(confirm_button(ui, "reset_deck", 67))
        ui.dialog_texts = ["Deck Reset", "All cards in the Main and Extra Deck will be removed. Do you wish to proceed?",
                           "CANCEL", "YES"]
        ui.buttons.insert(0, Record(match_label="CANCEL", texts=["CANCEL"], btn_ptr=63))
        self.assertFalse(confirm_button(ui, "reset_deck", 63))
        self.assertTrue(confirm_button(ui, "reset_deck", 65))
        self.assertFalse(confirm_button(ui, "save", 65))
        for s in ("清空当前卡组？", "是否移除卡组中的所有卡片？", "確定要刪除卡組中全部卡片嗎？"):
            ui.dialog_texts = [s]
            self.assertTrue(confirm_button(ui, "reset_deck", 65))
        for s in ("Leave changes?", "Purchase item?", "Craft cards and save this deck?", "",
                  "是否不保存当前卡组并退出？", "卡组更改将不会保存，是否退出？", "Don't save this deck?",
                  "Don't remove all cards from this deck?", "是否删除当前卡组？", "刪除卡組？", "是否移除当前卡组？"):
            ui.dialog_texts = [s]
            self.assertFalse(confirm_button(ui, "save", 65))
            self.assertFalse(confirm_button(ui, "reset_deck", 65))
        ui.dialog_texts = ["Save this deck?"]
        self.assertTrue(confirm_button(ui, "save", 65))
        ui.buttons.append(button)
        self.assertFalse(confirm_button(ui, "save", 65))

    def test_changed_window_or_hover_blocks_the_actual_input(self):
        reader = Record(db=Record(_cid_map={}))
        window = Mock(pid=123)
        driver = Record(win=window, _get_pointed_addr=lambda: 5)
        m = deck_manager(reader, driver, lambda: False, Mock())
        m.check_selected = Mock()
        m.bound, m.button = Record(pid=123), 5
        driver.win.left_click()
        window.left_click.assert_called_once()
        window.reset_mock()
        window.pid = 124
        with self.assertRaises(EditorChanged):
            driver.win.left_click()
        window.pid = 123
        driver._get_pointed_addr = lambda: 6
        with self.assertRaises(EditorChanged):
            driver.win.left_click()
        m.check_selected.side_effect = EditorChanged()
        with self.assertRaises(EditorChanged):
            driver.win.right_click()
        window.left_click.assert_not_called()
        window.right_click.assert_not_called()
