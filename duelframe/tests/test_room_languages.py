"""Room controls use the game locale independently from the desktop locale."""
from types import SimpleNamespace as Item
import unittest
from unittest.mock import Mock

from duelframe.live.direct import confirmation
from duelframe.live.events import ROOM
from duelframe.live.press import binary_control
from duelframe.live.series import next_button, result_button, room_return_button, turn_button
from duelframe.windows.deck import DeckManager
from duelframe.windows.reader import MasterDuelReader


def button(group, path, text):
    return Item(group=group, go_path=path, texts=[text], match_label=text, btn_ptr=42)


def screen(view, *buttons):
    return Item(top_view=view, buttons=buttons, dialog_stack=[], in_duel=False, duel_over=False,
                dialog_texts=[], toss=None)


class RoomLanguage(unittest.TestCase):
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
