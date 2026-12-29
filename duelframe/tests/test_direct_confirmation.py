"""A binary prompt has a label, independently of the chosen answer."""
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch
from collections import Counter

from duelframe.live.direct import Direct, confirmation
from duelframe.live.events import ROOM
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
