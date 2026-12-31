"""Room controls use the game locale independently from the desktop locale."""
from types import SimpleNamespace as Item
import unittest
from unittest.mock import Mock, patch

from duelframe.live.direct import confirmation
from duelframe.live.events import ROOM
from duelframe.live.press import binary_control
from duelframe.live.series import Series, next_button, result_button, room_return_button, turn_button
from duelframe.windows.deck import DeckManager
from duelframe.windows.reader import MasterDuelReader


def button(group, path, text):
    return Item(group=group, go_path=path, texts=[text], match_label=text, btn_ptr=42)


def screen(view, *buttons):
    return Item(top_view=view, buttons=buttons, dialog_stack=[], in_duel=False, duel_over=False,
                dialog_texts=[], toss=None)


class RoomLanguage(unittest.TestCase):
    @patch("duelframe.live.series.press")
    def test_room_selector_rechecks_player_and_page_after_hover(self, press):
        s = Series.__new__(Series)
        s.mode, s.coin, s.coin_conflict, s.chosen, s.second = ROOM, "heads", False, False, True
        s.pid, s.say, s.check = 12, Mock(), Mock()
        win = Item(find_window=lambda pid:1, before_button=Mock())
        def click(*args, **kwargs):
            win.delivery()
            return True, ""
        s.driver = Item(win=win, _click_button=click)
        first,second = button("Toss","ButtonFirst","先攻"), button("Toss","ButtonSecond","後攻")
        first.btn_ptr, second.btn_ref = 41, object()
        page = screen("DuelStartViewController", first, second)
        page.content_stack = ["RoomViewController", page.top_view]
        s.turn_context = page.top_view, tuple(page.content_stack)
        s.read = Mock(return_value=page)
        page.dialog_texts = ["対戦相手が先攻・後攻を選択しています"]
        self.assertFalse(s.click(second,"后攻"))
        page.dialog_texts = []
        page.toss = "tails"
        self.assertFalse(s.click(second,"后攻"))
        page.toss = "heads"
        page.content_stack.pop(0)
        self.assertFalse(s.click(second,"后攻"))
        press.assert_not_called()
        page.content_stack.insert(0,"RoomViewController")
        self.assertTrue(s.click(second,"后攻"))
        press.assert_called_once()

    def test_choosing_player_text_protects_against_stale_toss_buttons(self):
        a, b = button("Toss","ButtonFirst","先攻"), button("Toss","ButtonSecond","後攻")
        menu = screen("DuelStartViewController",a,b)
        for message in ("对手正在选择先攻或后攻", "對方正在選擇先攻或後攻",
                        "対戦相手が先攻・後攻を選択しています", "Opponent is choosing"):
            menu.dialog_texts = [message]
            self.assertIsNone(turn_button(menu, ROOM, True))

    # Representative localized captions. Card/UI identifiers have the same
    # meaning across languages even when the title omits the card name.
    locales = (
        ("zh-CN","开始决斗","先攻","后攻","现在发动效果吗？","否","是","青眼白龙"),
        ("zh-TW","開始決鬥","先攻","後攻","要立即使用效果嗎？","否","是","青眼白龍"),
        ("ja-JP","デュエル開始","先攻","後攻","今すぐ効果を使用しますか？","いいえ","はい","青眼の白龍"),
        ("en-US","Begin Duel","Going First","Going Second","Use the effect now?","No","Yes","Blue-Eyes White Dragon"),
    )

    def test_name_lookup_uses_current_game_language(self):
        for locale, *_, name in self.locales:
            manager = Item(resolve_card=Mock(return_value=(71, "青眼白龙", name)))
            with self.subTest(locale=locale):
                self.assertEqual(DeckManager._choose_search_text(manager, "71", locale)[0], name)

    def test_confirmation_with_two_equal_labels_in_each_locale(self):
        for locale, _, _, _, message, no, yes, _ in self.locales:
            with self.subTest(locale=locale):
                label = MasterDuelReader._read_tmp_text("<color=red>" + message + "</color>\n")
                prompt = Item(kind="DIALOG", dialog_type="YesNo", summary=label,
                              raw_data=dict(dialog_source="confirmDialog",text_id=0,ui_msg=label,
                                            confirmation=(55,0,42,label,no,yes)),
                              options=[Item(index=i, action_type="dialog") for i in range(2)])
                hand = Item(prompt=lambda:prompt, room=Item(dialog=lambda _:dict(mix=[[5,71],[5,71]])))
                self.assertTrue(binary_control(prompt,1))
                for value in (0,1):
                    row = dict(api="dialog",card_id=71,text_id=1,args=[value])
                    self.assertEqual(confirmation(hand,("RunDialog",3,1,52),row),{"question":message})
                prompt.raw_data["confirmation"] = (55,0,42,label,yes,yes)
                self.assertFalse(binary_control(prompt,1))

    def test_private_room_lobby_choice_and_result(self):
        for locale, start, first, second, _, no, yes, _ in self.locales:
            with self.subTest(locale=locale):
                begin = button("Room", "EntryButtonGroup/ButtonEntry", start)
                self.assertIs(next_button(screen("RoomViewController", begin), ROOM), begin)
                a, b = button("Toss", "ButtonFirst", first), button("Toss","ButtonSecond",second)
                menu = screen("DuelStartViewController", b, a)
                menu.toss = "heads"
                self.assertIs(turn_button(menu,ROOM,False),a)
                self.assertIs(turn_button(menu,ROOM,True),b)
                for menu.toss in ("tails","conflict"):
                    self.assertIsNone(turn_button(menu,ROOM,False))
                forward = button("DuelEndMessage","Group/NextButton",yes)
                result = screen("DuelClient",forward)
                result.duel_over = result.in_duel = True
                self.assertIs(result_button(result),forward)
                back = button("DuelResultGroup","MenuButtons/BackButton",no)
                self.assertIs(room_return_button(screen("DuelResultViewController",back)),back)
                result.dialog_stack = ["Other"]
                self.assertIsNone(result_button(result))
