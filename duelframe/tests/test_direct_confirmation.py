"""A binary prompt has a label, independently of the chosen answer."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch
from collections import Counter,deque
import struct

from duelframe.live.direct import Direct, confirmation
from duelframe.live.events import ROOM
from duelframe.live.clicks import Clicks
from duelframe.live.packets import EFFECT
from duelframe.shadow.client import OutOfSync


class LocalConfirmation(unittest.TestCase):
    def setUp(self):
        self.ask = ("RunDialog",3,1,52)
        self.row = dict(api="dialog",args=[1],card_id=71,text_id=1)
        self.panel = Obj(kind="DIALOG",dialog_type="YesNo",
                         options=[Obj(index=i,action_type="dialog") for i in range(2)],
                         raw_data=dict(ui_msg="Continue with the effect?",dialog_source="confirmDialog"))
        self.hand = Mock()
        self.hand.prompt.return_value = self.panel
        self.hand.room.dialog.return_value = dict(mix=[[1,57],[5,71]])

    def test_labels_are_bound_locally_for_both_answers(self):
        for answer in (1,0):
            row = dict(self.row,args=[answer])
            self.assertEqual(confirmation(self.hand,self.ask,row),{"question":self.panel.raw_data["ui_msg"]})
            self.assertNotIn("question",row)
            self.assertEqual(row["args"],[answer])

    def test_no_label_binds_an_unrelated_prompt(self):
        self.assertEqual(confirmation(self.hand,("RunDialog",4,1,52),self.row),{})
        self.assertEqual(confirmation(self.hand,self.ask,dict(self.row,card_id=0)),{})
        self.hand.prompt.assert_not_called()
        self.panel.dialog_type = "Ok"
        self.assertIsNone(confirmation(self.hand,self.ask,self.row))
        self.panel.dialog_type = "Confirm"
        self.panel.raw_data["dialog_source"] = "selectDialog"
        self.assertIsNone(confirmation(self.hand,self.ask,self.row))
        self.panel.raw_data["dialog_source"] = "confirmDialog"
        self.panel.options.pop()
        self.assertIsNone(confirmation(self.hand,self.ask,self.row))

    def test_callback_binds_the_next_unlabelled_confirmation_to_its_own_panel(self):
        ask = ("RunDialog",3,1,0)
        row = dict(self.row,card_id=0)
        self.assertEqual(confirmation(self.hand,self.ask,row,callbacks=True),
                         {"question":self.panel.raw_data["ui_msg"]})
        self.assertEqual(row["card_id"],0)
        self.hand.room.dialog.return_value = dict(mix=[[1,336],[8,2]])
        self.panel.raw_data["ui_msg"] = "解放两只怪兽？"
        self.assertEqual(confirmation(self.hand,ask,row,callbacks=True),{"question":"解放两只怪兽？"})
        self.assertEqual(confirmation(self.hand,ask,row),{})
        self.hand.prompt.return_value = None
        self.assertIsNone(confirmation(self.hand,ask,row,callbacks=True))

    def test_conflicts_fail_before_issuing(self):
        for change in (dict(card_id=23),dict(args=[2]),dict(value=1),dict(text_id=2)):
            with self.assertRaises(OutOfSync):
                confirmation(self.hand,self.ask,dict(self.row,**change))
        self.panel.raw_data["ui_msg"] = " "
        self.assertIsNone(confirmation(self.hand,self.ask,self.row))

    def test_another_card_label_never_authorizes_an_ambiguous_question(self):
        self.hand.room.dialog.return_value["mix"].append([5, 83])
        with self.assertRaises(OutOfSync):
            confirmation(self.hand,self.ask,self.row)

    def test_repeated_insertions_only_label_the_same_binary_question(self):
        for repeats in (2, 3, 5):
            self.hand.room.dialog.return_value["mix"] = [[1, 270]] + [[5, 71]] * repeats
            for value in (0, 1):
                answer = confirmation(self.hand, self.ask, dict(self.row, args=[value]))
                self.assertEqual(answer, {"question": self.panel.raw_data["ui_msg"]})
        self.panel.raw_data["dialog_source"] = "selectDialog"
        self.assertIsNone(confirmation(self.hand, self.ask, self.row))

    def test_missing_or_conflicting_insertions_are_input_failures(self):
        from duelframe.live.activity import failure_code
        for labels in ([], [71, 0], [83, 71], [71, 83, 71], [71, 71.0]):
            self.hand.room.dialog.return_value["mix"] = [[1, 270]] + [[5, v] for v in labels]
            with self.subTest(labels=labels), self.assertRaises(OutOfSync) as caught:
                confirmation(self.hand, self.ask, self.row)
            self.assertEqual(failure_code(caught.exception), "input")
        self.hand.prompt.assert_not_called()

    def test_incoming_receipt_during_panel_read_prevents_duplicate_action(self):
        h = self.hand
        h.mode, h.counts, h.patience, h.simulation = ROOM, Counter(), 10, None
        h.reader._pid, h.net.shown = 123, True
        h.net.items = []
        def inspect():
            h.net.items.append((7,[1]))
            return self.panel
        h.answer.side_effect = lambda: h.net.items.pop() if h.net.items else None
        h.advanced.side_effect = lambda: bool(h.net.items)
        h.prompt.side_effect = inspect
        with patch("duelframe.live.direct.Link"), patch("duelframe.live.direct.active",return_value=True), \
                patch("duelframe.live.direct.now",return_value=0):
            direct = Direct(h)
            direct.bound = True
            direct.link.read.return_value = None
            self.assertEqual(direct.do(self.ask,[self.row],[self.row],(7,[1])),(7,[1]))
            direct.link.send.assert_not_called()

    def test_read_only_room_list_uses_the_checked_button_without_an_engine_answer(self):
        h = self.hand
        h.mode,h.counts,h.simulation = ROOM,Counter(),None
        h.reader._pid = 123
        h.room = Obj(me=1,names=dict(listType=5,itemMax=3,selMin=0,selMax=0,itemUids=[7,8,13]))
        h.do.return_value = (7,[0])
        args = (("RunList",1,5,0),[],[],None)
        with patch("duelframe.live.direct.Link"):
            d = Direct(h)
            self.assertEqual(d.do(*args),(7,[0]))
            h.do.assert_called_once_with(*args)
            d.link.send.assert_not_called()
            self.assertEqual(d.seq,0)
            h.room.names["selMax"] = 1
            with patch.object(d,"_drive",return_value=()) as run:
                self.assertEqual(d.do(*args),())
                run.assert_called_once()
            h.do.assert_called_once()

    def test_the_next_engine_dialog_owns_its_receipt_even_after_a_refresh(self):
        h = self.hand
        h.mode,h.counts,h.simulation = ROOM,Counter(),None
        h.reader._pid = 123
        ask = ("RunDialog",3,350,0)
        rows = [dict(api="dialog",args=[i],text_id=350) for i in (1,0)]
        def verify(*_):
            self.assertTrue(h.pending_dialog)
            raise OutOfSync("stopped")
        with patch("duelframe.live.direct.Link"):
            direct = Direct(h)
            with patch.object(direct,"_drive",side_effect=verify),self.assertRaises(OutOfSync):
                direct.do(ask,rows,rows[:1],(7,[1]))
            self.assertFalse(h.pending_dialog)

    def test_delivery_rechecks_the_receipt_after_foreground_validation(self):
        ask = ("RunDialog",3,350,0)
        rows = [dict(api="dialog",args=[i],text_id=350) for i in (1,0)]
        refresh = ("packet",struct.pack(">B4i",EFFECT,39,0,0,0),10)
        newer = ("packet",struct.pack(">B4i",EFFECT,56,1,6,0),11)
        for late,expected in ((("answer",7,[1]),(7,[1])),(newer,())):
            h = Clicks.__new__(Clicks)
            h.mode,h.counts,h.patience,h.simulation = ROOM,Counter(),5,None
            h.reader,h.room,h.say = Obj(_pid=27),Obj(me=1),Mock()
            h.net = Obj(shown=True,items=deque([refresh]),pump=Mock())
            h.ours = Mock(side_effect=lambda:h.net.items.append(late))
            h.tend = Mock()
            with patch("duelframe.live.direct.Link"),patch("duelframe.live.direct.active",return_value=True), \
                    patch("duelframe.live.direct.now",return_value=0):
                d = Direct(h)
                d.bound = True
                d.link.read.return_value = None
                self.assertEqual(d.do(ask,rows,rows[:1],(7,[1])),expected)
                d.link.send.assert_not_called()
            self.assertEqual(list(h.net.items),[refresh] if expected else [refresh,newer])
            h.ours.assert_called_once()
            self.assertFalse(h.pending_dialog)
