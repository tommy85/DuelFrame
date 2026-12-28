"""Only a confirmed public payment can change the other field in a placement preview."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import engine as d
from duelframe.shadow.placement import next_request, public_step


class TributePlacement(unittest.TestCase):
    def setUp(self):
        counts = [[0]*18 for _ in range(2)]
        counts[1][4], counts[1][d.HAND] = 1, 3
        card = dict(player=1, locate=4, index=0, face_up=True, card_id=71, overlay=0)
        board = dict(my_player=0, turn=2, turn_player=0, phase=2, lp=[8000,4000], counts=counts, cards=[card])
        choice = dict(api="target",args=[1,4,0,12],card_id=71)
        self.before = dict(facts=dict(log=[]), frame=dict(board=board, choices=[choice]))
        self.after = deepcopy(self.before)
        result = self.after["frame"]["board"]
        result["cards"] = [dict(player=1,locate=d.GRAVE,index=0,face_up=True,card_id=71)]
        result["counts"][1][4], result["counts"][1][d.GRAVE] = 0, 1
        self.after["armed"] = True
        self.after["frame"]["choices"] = [dict(api="target",args=[1,i,0,12],card_id=0) for i in (0,1,3,4)]
        self.tribute = [((1,4,0),(1,d.GRAVE,0),71)]

    def test_opposing_release_needs_the_exact_public_change(self):
        self.assertFalse(public_step(self.before,self.after,0))
        self.assertTrue(public_step(self.before,self.after,0,self.tribute))
        for key, value in (("face_up",False), ("overlay",1), ("card_id",0), ("index",1)):
            before = deepcopy(self.before)
            before["frame"]["board"]["cards"][0][key] = value
            self.assertFalse(public_step(before,self.after,0,self.tribute))
        for key, value in (("face_up",False), ("card_id",72), ("index",1), ("locate",d.HAND)):
            after = deepcopy(self.after)
            after["frame"]["board"]["cards"][0][key] = value
            self.assertFalse(public_step(self.before,after,0,self.tribute))
        for zone in (d.HAND, d.DECK, d.EXTRA, d.GRAVE):
            after = deepcopy(self.after)
            after["frame"]["board"]["counts"][1][zone] += 1
            self.assertFalse(public_step(self.before,after,0,self.tribute))
        self.assertFalse(public_step(self.before,self.after,0,self.tribute*2))

    def test_payment_matches_selected_instance_owner_and_tribute_reason(self):
        for problem in ("", "instance", "reason", "source", "hidden", "owner", "face", "other input",
                        "hidden target", "named zone", "occupied zone"):
            with self.subTest(problem=problem):
                before, after = deepcopy(self.before), deepcopy(self.after)
                if problem == "hidden target":
                    before["frame"]["board"]["cards"][0]["face_up"] = False
                if problem == "named zone":
                    after["frame"]["choices"][-1]["card_id"] = 999
                if problem == "occupied zone":
                    for window in (before, after):
                        window["frame"]["board"]["counts"][1][0] = 1
                s = SimpleNamespace(me=0,uid=Mock(return_value=23),card=Mock(return_value=71),answer=Mock(),
                                    e=Mock(),public=Mock(),seat=Mock())
                s.e.waiting = ("WaitInput",7,90,-1,int(problem=="other input"))
                s.seat.prompt = s.e.waiting[:4]
                s.seat.earlier.return_value = None
                s.seat.request.return_value = after
                def play(engine, calls, seen):
                    old, new = (1 << 14) | (4 << 1) | 1, (1 << 14) | (d.GRAVE << 1) | 1
                    old ^= {"hidden":1 << 14, "source":2}.get(problem,0)
                    new ^= {"owner":1, "face":1 << 14}.get(problem,0)
                    who = (8 << 16) | 23
                    who ^= {"reason":1 << 16, "instance":2}.get(problem,0)
                    seen.append(("CardMove",who,old,new))
                    return s.e.waiting[:4]
                with patch.object(d,"after",side_effect=play):
                    result = next_request(s,before,0,90,{})
                if problem:
                    self.assertIsNone(result)
                else:
                    self.assertIs(result, after)
