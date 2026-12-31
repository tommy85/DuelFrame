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
    def test_japanese_client_uses_the_ex_deck_caption_and_keeps_the_cancel_button(self):
        ui = dialog("メインデッキ、EXデッキに入っているカードを全て取り除きます。\nよろしいですか？",
                    "はい", "キャンセル")
        ui.dialog_texts.insert(0, "デッキのリセット")
        self.assertIs(editor_choice(ui,"reset_deck"),ui.buttons[0])
        self.assertIsNone(editor_choice(ui,"save"))
        ui.dialog_texts[1] = "メインデッキ、EXデッキに入っているカードを全て分解します。よろしいですか？"
        self.assertIsNone(editor_choice(ui,"reset_deck"))

    def test_localized_unowned_warning_needs_an_explicit_template_and_only_save_or_cancel(self):
        cases = (
            ("保存牌组","此牌组包含未拥有的卡片，无法在决斗中使用。","取消","合成"),
            ("保存牌組","此牌組包含未擁有的卡片，無法在決鬥中使用。","取消","合成"),
            ("デッキを保存します","このデッキは未所持カードが投入されているためデュエルで使用できません。","キャンセル","生成"),
        )
        for title, warning, cancel, craft in cases:
            with self.subTest(title=title):
                ui = dialog(warning,"保存",cancel)
                ui.dialog_texts.insert(0,title)
                ui.buttons.reverse()
                self.assertIsNone(editor_choice(ui,"save"))
                self.assertIsNone(editor_choice(ui,"reset_deck",template=True))
                self.assertTrue(confirm_button(ui,"save",1,template=True))
                self.assertFalse(confirm_button(ui,"save",2,template=True))
                for pointer in (0,1):
                    ui.buttons[0].btn_ptr = pointer
                    self.assertIsNone(editor_choice(ui,"save",template=True))
                ui = dialog(warning,"保存",craft)
                ui.dialog_texts.insert(0,title)
                self.assertIsNone(editor_choice(ui,"save",template=True))

    def test_simplified_chinese_editor_reset_is_specific_to_the_cards_in_the_open_deck(self):
        ui = dialog("即将移除主牌组、额外牌组中的全部卡片。\n是否执行？", "是", "取消")
        ui.dialog_texts.insert(0, "重置牌组")
        self.assertTrue(confirm_button(ui, "reset_deck", 1))
        self.assertFalse(confirm_button(ui, "reset_deck", 2))
        self.assertIsNone(editor_choice(ui, "save"))
        for wrong in ("即将删除牌组。是否执行？", "即将分解主牌组、额外牌组中的全部卡片。是否执行？",
                      "即将移除主牌组、额外牌组中的全部卡片。是否合成？"):
            ui.dialog_texts[1] = wrong
            self.assertIsNone(editor_choice(ui, "reset_deck"))

    def test_neither_titles_nor_conflicting_button_texts_authorize_an_edit(self):
        for title, action in (("重置牌组","reset_deck"), ("重置牌組","reset_deck"),
                              ("保存牌组","save"), ("儲存牌組","save")):
            self.assertIsNone(editor_choice(dialog(title,"是","取消"), action))
        for operation in ("合成", "分解", "删除", "拆解", "購入"):
            ui = dialog("是否重置当前牌组？","是","取消")
            self.assertTrue(confirm_button(ui,"reset_deck",1))
            ui.buttons[0].texts.append(operation)
            self.assertIsNone(editor_choice(ui,"reset_deck"))

    def test_traditional_reset_and_simplified_save_receipts(self):
        ui = dialog("即將移除主牌組、額外牌組中的全部卡片。 是否執行？","是","取消")
        ui.dialog_texts.insert(0, "重置牌組")
        self.assertTrue(confirm_button(ui,"reset_deck",1))
        manager = Mock(template=False)
        manager._click_selection_btn.return_value = True,""
        sent = {}
        for message in ("是否保存当前牌组？","牌组已保存。"):
            ui = dialog(message, "确认", "取消")
            for _ in range(2):
                accept_dialog(manager,1,ui,"save",sent,[])
        self.assertEqual(manager._click_selection_btn.call_count, 2)
        self.assertEqual(list(sent), ["save","saved"])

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
                              ("牌组已保存。","确认","返回"), ("是否儲存當前牌組？","儲存","取消"),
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
