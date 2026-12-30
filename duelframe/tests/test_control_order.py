"""The active player's older control effect expires first."""
from contextlib import nullcontext
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock,patch

from duelframe.shadow import control
from duelframe.shadow.rules import Rules


class Control(TestCase):
    def scene(self):
        s = Rules()
        s.me,s.him = 1,0
        s.next,s.cursor = 0,14
        s.public = Obj(chain=[],locked=[],resolving=None,activating=None)
        s.waiting = ("RunDialog",4,1,1,0)
        s.e = Mock(waiting=s.waiting)
        s.e.side_effect = lambda op,*a:dict(DuelGetTurnNum=4,DuelWhichTurnNow=0,DuelGetCurrentPhase=5,
            DuelGetCardFace=1,DuelGetCardNum=1,DuelGetCardTurn=0)[op]
        s.want = [["CardHappen",16402,90,11<<16,90],["CardLockon",1,6,0,0],["ChainSet",0,9,1,90],
                  ["ChainRun",0,9,1,90],["ChainStep",0,9,0,90],
                  ["CardMove",1<<16,16397,16392,92],["ChainEnd",0,9,1,90],
                  ["CardHappen",16399,91,11<<16,91],["CardLockon",0,4,0,0],["ChainSet",257,7,1,91],
                  ["ChainRun",257,7,1,91],["ChainStep",257,7,0,91],
                  ["CardMove",1<<16,16392,16393,92],["ChainEnd",257,7,1,91],
                  ["TurnChange",1,0,0,0],["PhaseChange",1,0,0,0]]
        s.uids = [6,5,6,6,0,5,6,7,5,7,7,0,5,7,0,0]
        s.uid = lambda p,z,i:5 if (p,z,i)==(1,4,0) else 0
        s.card = {5:92,6:90,7:91}.get
        self.first = [90,0,18,0,4<<16,5]
        self.later = [91,0,18,0,4<<16,5]
        s.e.list.side_effect = [dict(items=[self.first]),dict(items=[self.later])]
        s.asked = []
        for j,ask in enumerate((["RunDialog",4,1,3],["WaitInput",4,0,2],["RunDialog",4,1,3],
                                 ["WaitInput",4,0,2],["WaitInput",1,0,-1])):
            counts = [[0]*18 for _ in (0,1)]
            counts[1][4] = 1
            board = dict(my_player=1,turn=4+int(j==4),turn_player=int(j==4),phase=0 if j==4 else 5,counts=counts,
                         cards=[dict(player=1,locate=4,index=0,card_id=92,face_up=True,turned=False)])
            choices = ([dict(api="dialog",args=[1]),dict(api="dialog",args=[0])] if ask[0]=="RunDialog" else
                       [dict(api="draw",args=[1,15,0,13])] if j==4 else [dict(api="pass",args=[])])
            if j==1:
                choices.append(dict(api="command",args=[1,18,0,3],card_id=91,phase_item=4))
            packet = dict(frame=dict(board=board,choices=choices,window=ask[0],subtype=ask[1]),
                          facts=dict(ask=ask,log_at=14,log=s.want[14:] if j==4 else [],
                                     chain=[],resolving=None,locked=[],activating=None))
            if j<4:
                packet["row"] = int(j==1)
            s.asked.append(dict(ask=ask,end=16 if j==4 else 14,said=[packet]))
        self.steps = [(("DuelDlgSetResult",1),("WaitInput",4,0,2,0)),
                      (("DuelComDoCommand",0,18,0,3),("RunDialog",4,1,0,0)),
                      (("DuelDlgSetResult",0),("RunDialog",4,1,3,1)),
                      (("DuelDlgSetResult",1),("WaitInput",4,0,2,1))]
        return s

    def check(self,s,extra=None):
        def advance(engine,calls,seen):
            command,answer = self.steps.pop(0)
            self.assertEqual(calls,[command])
            if extra and command[0]=="DuelComDoCommand":
                seen.append(extra)
            seen.append(answer[:4])
            engine.waiting = answer
            return answer[:4]
        with patch.object(control.d,"aside",return_value=nullcontext()),patch.object(control.d,"after",side_effect=advance):
            return control.expires_first(s)

    def test_matching_control_expirations_are_on_the_same_instance(self):
        s = self.scene()
        self.assertTrue(self.check(s))
        self.assertFalse(self.steps)
        self.assertFalse(self.check(self.scene(),("CardMove",65536,16393,16384)))

    def test_changed_link_or_other_instance_is_not_silent_expiry(self):
        for fault in ("first","second","uid","transfer","later","missing","board","answer","move","other turn",
                      "source","layer","face","opened","invalid","draw"):
            s = self.scene()
            if fault=="first": self.first[0] = 88
            if fault=="second": self.later[5] = 4
            if fault=="uid": s.uids[5] = 8
            if fault=="transfer": s.want[12][2] += 2
            if fault=="source": s.uids[0] = s.uids[2] = s.uids[3] = s.uids[6] = 5
            if fault=="layer": s.want[2][3] = 2
            if fault=="face":
                s.want[5][2] += 32768
                s.want[5][3] += 32768
            if fault=="opened": s.asked[0]["said"][0]["row"] = 1
            if fault=="invalid": s.asked[3]["said"][0]["frame"]["choices"] = [dict(api="target",args=[1])]
            if fault=="draw": s.asked[4]["said"][0]["frame"]["choices"] = []
            if fault=="later": s.asked[3]["said"][0]["frame"]["choices"] = s.asked[1]["said"][0]["frame"]["choices"]
            if fault=="missing": s.asked.pop()
            if fault=="board": s.asked[-1]["said"][0]["frame"]["board"]["cards"][0]["card_id"] = 100
            if fault=="answer": s.asked[1]["said"][0]["row"] = 0
            if fault=="move": s.want[14] = ["CardMove",0,16393,16417,92]
            if fault=="other turn": s.asked[-1]["said"][0]["frame"]["board"]["turn"] += 1
            self.assertFalse(self.check(s),fault)

    def test_accepted_response_needs_its_menu_before_the_draw(self):
        s = self.scene()
        s.asked.insert(-1,s.asked[2])
        self.assertFalse(self.check(s))
        s = self.scene()
        s.asked[-1:-1] = s.asked[2:4]
        self.assertTrue(self.check(s))
