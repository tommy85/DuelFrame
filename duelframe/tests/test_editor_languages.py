"""Localized deck prompts still require a unique positive action."""
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock

from duelframe.live.decks import EditorChanged, accept_dialog, confirm_button, editor_choice, save_received, saved_slot


def dialog(prompt, yes, cancel):
    buttons = [Record(match_label=t, label=t, texts=[t], btn_ptr=i, btn_ref=object(), x=100*i)
               for i,t in enumerate((yes,cancel),1)]
    return Record(connected=True, in_duel=False, dialog_stack=["Confirmation"],
                  dialog_texts=[prompt,cancel,yes], buttons=buttons)


class LocalizedDecks(unittest.TestCase):
    def test_unowned_save_warning_requires_a_template_and_exact_controls(self):
        prompt = "This Deck cannot be used for Duels because it contains Cards you do not own."
        ui = dialog(prompt,"SAVE","CANCEL")
        ui.dialog_texts.insert(0,"Save Deck")
        self.assertIsNone(editor_choice(ui,"save"))
        self.assertIsNone(editor_choice(ui,"reset_deck",template=True))
        self.assertTrue(confirm_button(ui,"save",1,template=True))
        self.assertFalse(confirm_button(ui,"save",2,template=True))
        manager = Mock(template=True)
        manager._click_selection_btn.return_value = True,""
        sent = {}
        for _ in range(2):
            accept_dialog(manager,1,ui,"save",sent,[])
        manager._click_selection_btn.assert_called_once()
        ui.dialog_texts.append("Generate missing cards?")
        self.assertIsNone(editor_choice(ui,"save",template=True))
        ui.dialog_texts.pop()
        ui.buttons[1].match_label = "Generate"
        self.assertIsNone(editor_choice(ui,"save",template=True))

    def test_no_dialog_requires_a_new_saved_version(self):
        target = {(7, 2): 1}
        before = {1: ("mine", 50, target)}
        self.assertFalse(save_received(before, before, 1, "mine", target))
        for value in (None, "", " "):
            self.assertFalse(save_received({1: (value, 50, target)}, before, 1, "mine", target))
        empty = saved_slot({"Deck": {"list": {}, "num": 0}}, 0, "mine")
        self.assertTrue(save_received(empty, before, 0, "mine", target))
        self.assertFalse(save_received(before, {1: ("mine", 51, {(7,1):1})}, 1, "mine", target))
        self.assertFalse(save_received(before, {2: ("mine", 51, target)}, 1, "mine", target))
        self.assertTrue(save_received(before, {1: ("mine", 51, target)}, 1, "mine", target))
        self.assertTrue(save_received(before, {**before, 2: ("new", 52, target)}, 0, "new", target))

    def test_one_save_then_one_receipt_and_no_repeat_while_animating(self):
        manager, sent = Mock(), {}
        manager._click_selection_btn.return_value = True, ""
        for title in ("デッキを保存しますか？", "デッキを保存しますか？", "デッキを保存しました。", "デッキを保存しました。"):
            accept_dialog(manager, 1, dialog(title, "はい", "いいえ"), "save", sent, [])
        self.assertEqual(manager._click_selection_btn.call_count, 2)
        with self.assertRaises(EditorChanged):
            accept_dialog(manager, 1, dialog("Save this deck?", "Yes", "No"), "save", sent, [])
        with self.assertRaises(EditorChanged):
            accept_dialog(manager, 1, dialog("Leave?", "Yes", "No"), "save", {}, [])
        manager._click_selection_btn.return_value = False, "not pressed"
        with self.assertRaises(EditorChanged):
            accept_dialog(manager, 1, dialog("清空当前卡组？", "是", "否"), "reset_deck", {}, [])

    def test_reset_matches_the_message_and_positive_control_in_any_order(self):
        for prompt,yes,no in (("Remove all cards from this deck?", "Yes", "Cancel"),
                              ("移除主卡组和额外卡组中的所有卡片，是否继续？","确定","取消"),
                              ("確定要清空當前卡組嗎？","確定","取消"),
                              ("デッキをリセットしますか？","はい","いいえ"),
                              ("デッキのカードをすべて外しますか？","すべて外す","キャンセル"),
                              ("デッキリセット メインデッキ・エクストラデッキのカードを全て外します。よろしいですか？",
                               "リセットする","キャンセル")):
            with self.subTest(prompt=prompt):
                ui = dialog(prompt,yes,no)
                self.assertIs(editor_choice(ui, "reset_deck"), ui.buttons[0])
                self.assertTrue(confirm_button(ui, "reset_deck", 1))
                self.assertFalse(confirm_button(ui, "reset_deck", 2))
                self.assertIsNone(editor_choice(ui, "save"))

    def test_save_does_not_confirm_related_actions(self):
        for prompt,yes,no in (("Save this deck?", "Yes", "Cancel"), ("是否保存当前卡组？","保存","取消"),
                              ("このデッキを保存しますか？","保存する","いいえ"), ("デッキを保存しました。","ＯＫ","戻る")):
            with self.subTest(prompt=prompt):
                ui = dialog(prompt,yes,no)
                self.assertIs(editor_choice(ui, "save"), ui.buttons[0])
                self.assertIsNone(editor_choice(ui, "reset_deck"))
                ui.buttons.append(ui.buttons[0])
                self.assertIsNone(editor_choice(ui, "save"))
        for text in ("デッキを保存せずに終了しますか？","このカードを生成しますか？","デッキを削除しますか？",
                     "是否删除当前卡组？","是否合成并保存卡组？","Purchase and save this deck?", ""):
            with self.subTest(prompt=text):
                ui = dialog(text,"はい","いいえ")
                self.assertIsNone(editor_choice(ui, "reset_deck"))
                self.assertIsNone(editor_choice(ui, "save"))
