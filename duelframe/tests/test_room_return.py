"""A local room may show a duel score after the verified end screen."""
from types import SimpleNamespace as View
from unittest import TestCase
from unittest.mock import Mock, call, patch

from duelframe.live.events import ROOM
from duelframe.live.focus import Suspended
from duelframe.live.press import State
from duelframe.live.series import Series, room_return_button


def button(group="DuelResultGroup", path="MenuButtons/BackButton", pointer=10):
    return View(group=group, go_path=path, btn_ptr=pointer, btn_ref=object(), match_label="Return to menu")


def page(*buttons, name="DuelResultViewController", modal=False, playing=False):
    return View(top_view=name, in_duel=playing, duel_over=playing, buttons=list(buttons),
                dialog_stack=["dialog"] if modal else [])


class ReturnToRoom(TestCase):
    def setUp(self):
        self.back = button()
        self.complete = dict(shadow={"through_end":True}, changed=0, unforeseen=0)
        self.room = page(name="RoomViewController")
        self.end = button("DuelEndMessage", "DuelEnd/NextButton")
        self.old = page(self.end, name="DuelClient", playing=True)
        self.result = page(button(path="MenuButtons/SaveButton"), self.back)
        self.series = Series.__new__(Series)
        self.series.mode, self.series.dismissed = ROOM, False
        self.series.check, self.series.say = Mock(), Mock()

    def test_only_the_identified_room_result_control(self):
        self.assertIs(room_return_button(self.result),self.back)
        for current in (page(self.back,modal=True),page(self.back,playing=True),
                        page(self.back,name="Shop"),page(button(group="Other")),
                        page(button(path="MenuButtons/SaveButton")),page(button(pointer=0))):
            self.assertIsNone(room_return_button(current))
        with self.assertRaises(ValueError):
            room_return_button(page(self.back,button(pointer=20)))

    @patch("duelframe.live.series.time.sleep")
    def test_confirm_once_then_stop_at_the_same_lobby(self, sleep):
        s = self.series
        s.read = Mock(side_effect=[self.old,self.old,self.result,page(button(pointer=24)),self.room])
        s.click = Mock(return_value=True)
        s.leave_result(self.complete)
        self.assertEqual(s.click.call_args_list,
                         [call(self.end,"确认本局结果"),call(self.back,"确认结算页面")])
        s.click.reset_mock()
        s.read = Mock(side_effect=[self.room])
        s.leave_result(self.complete)
        s.click.assert_not_called()

    @patch("duelframe.live.series.press")
    def test_changed_page_after_hover_is_never_clicked(self, press):
        s = self.series
        s.pid = 1
        proxy = View(find_window=lambda pid:2,before_button=lambda:None)
        s.driver = View(win=proxy,_click_button=lambda *a,**kw:proxy.delivery())
        for ui in (page(button(pointer=99)),page(self.back,modal=True),self.room):
            s.read = Mock(return_value=ui)
            self.assertFalse(s.click(self.back,"确认结算页面"))
        press.assert_not_called()

    @patch("duelframe.live.series.time.sleep")
    def test_manual_result_confirmation_cannot_reopen_during_return(self, sleep):
        s = self.series
        s.read = Mock(side_effect=[self.result,self.old,self.room])
        s.click = Mock(return_value=True)
        s.leave_result(self.complete)
        s.click.assert_called_once_with(self.back,"确认结算页面")

    @patch("duelframe.live.press.left_button")
    @patch("duelframe.live.press.state")
    def test_busy_before_press_is_distinct_from_a_lost_confirmation(self, state, send):
        s = self.series
        s.pid = 1
        s.read = Mock(return_value=self.result)
        win = View(find_window=lambda pid:2,before_button=Mock())
        s.driver = View(win=win,_click_button=lambda *a,**kw:win.delivery())
        state.return_value = State(True,False,True,None,False)
        self.assertFalse(s.click(self.back,"确认结算页面"))
        send.assert_not_called()
        state.return_value = State(True,False,False,None,False)
        win.before_button.side_effect = [None,None,Suspended()]
        with self.assertRaisesRegex(RuntimeError,"已按下"):
            s.click(self.back,"确认结算页面")
        self.assertEqual(send.call_args_list,[call(True),call(False)])
        self.assertIsNone(win.delivery)

    def test_an_incomplete_or_modified_duel_never_advances(self):
        self.series.read, self.series.click = Mock(), Mock()
        for change in (dict(shadow={}),dict(changed=1),dict(unforeseen=1)):
            with self.assertRaises(RuntimeError):
                self.series.leave_result(dict(self.complete,**change))
        self.series.read.assert_not_called()
        self.series.click.assert_not_called()
