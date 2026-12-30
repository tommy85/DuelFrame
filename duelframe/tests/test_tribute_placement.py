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
        for problem in ("", "mark then move", "instance", "reason", "source", "hidden", "owner", "face", "other input",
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
                if problem == "mark then move":
                    s.uid.side_effect = [23,0]
                s.seat.prompt = s.e.waiting[:4]
                s.seat.earlier.return_value = None
                s.seat.request.return_value = after
                def play(engine, calls, seen):
                    old, new = (1 << 14) | (4 << 1) | 1, (1 << 14) | (d.GRAVE << 1) | 1
                    old ^= {"hidden":1 << 14, "source":2}.get(problem,0)
                    new ^= {"owner":1, "face":1 << 14}.get(problem,0)
                    who = (8 << 16) | 23
                    who ^= {"reason":1 << 16, "instance":2}.get(problem,0)
                    if problem == "mark then move":
                        seen.append(("TributeSet",1,4,23))
                    seen.append(("CardMove",who,old,new))
                    return s.e.waiting[:4]
                with patch.object(d,"after",side_effect=play):
                    result = next_request(s,before,0,90,{})
                if problem and problem != "mark then move":
                    self.assertIsNone(result)
                else:
                    self.assertIs(result, after)

    def test_opposing_zone_can_be_reserved_by_a_selected_tribute_before_it_moves(self):
        for fault in ("","wrong uid","wrong slot","wrong side","no mark","duplicate","reset","remark","replaced","other zone",
                      "unknown","different printing","new object","named zone","extra occupants"):
            with self.subTest(fault=fault):
                before,after = deepcopy(self.before),deepcopy(self.before)
                after["armed"] = True
                zone = 3 if fault == "other zone" else 4
                if fault == "other zone":
                    for q in (before,after):
                        q["frame"]["board"]["counts"][1][zone] = 1
                        q["frame"]["board"]["cards"].append(dict(player=1,locate=zone,index=0,card_id=71,face_up=True))
                if fault == "unknown":
                    before["frame"]["board"]["cards"][0]["face_up"] = False
                if fault == "extra occupants":
                    for q in (before,after):
                        q["frame"]["board"]["counts"][1][4] = 2
                after["frame"]["choices"] = [dict(api="target",args=[1,zone,0,12],
                                                  card_id=71 if fault=="named zone" else 0)]
                slots = [23,24 if fault=="replaced" else 23,25 if fault=="new object" else 23]
                s = SimpleNamespace(me=0,uid=Mock(side_effect=slots),answer=Mock(),e=Mock(),public=Mock(),seat=Mock(),
                                    card=Mock(return_value=72 if fault=="different printing" else 71))
                s.e.waiting = ("RunDialog",10,247,65536+90,0)
                s.seat.earlier.return_value = ("WaitInput",7,90,-1)
                s.seat.request.return_value = after
                def play(engine,calls,seen):
                    mark = ("TributeSet",0 if fault=="wrong side" else 1,
                            3 if fault=="wrong slot" else 4,24 if fault=="wrong uid" else 23)
                    if fault != "no mark":
                        seen.append(mark)
                    if fault == "duplicate":
                        seen.append(mark)
                    if fault == "reset":
                        seen.append(("TributeReset",1,4,23))
                    if fault == "remark":
                        seen.extend([("CutinSummon",0,6,90),("TributeReset",1,4,23),mark])
                    return s.e.waiting[:4]
                with patch.object(d,"after",side_effect=play):
                    result = next_request(s,before,0,90,{})
                self.assertIs(result,None if fault else after)

    def test_reset_during_a_later_payment_retires_the_earlier_reservation(self):
        for reset in (False,True):
            before = deepcopy(self.before)
            before["frame"]["choices"] = [dict(api="dialog",args=[1])]
            after = deepcopy(before)
            after["armed"] = True
            after["frame"]["choices"] = [dict(api="target",args=[1,4,0,12],card_id=0)]
            s = SimpleNamespace(me=0,uid=Mock(return_value=23),answer=Mock(),card=Mock(return_value=71),
                                e=Mock(),public=Mock(),seat=Mock())
            s.e.waiting = ("WaitInput",7,90,-1,0)
            s.seat.earlier.return_value = s.e.waiting[:4]
            s.seat.request.return_value = after
            def play(engine,calls,seen):
                if reset:
                    seen.append(("TributeReset",1,4,23))
                return s.e.waiting[:4]
            with patch.object(d,"after",side_effect=play):
                result = next_request(s,before,0,90,{(1,4,0):(71,23,True)})
            self.assertIs(result,None if reset else after)

    def test_animation_repeat_needs_the_same_selection_execution_and_public_exit(self):
        for fault in ("","source","missing cutin","wrong player","earlier","uid","wrong run",
                      "reset","twice","no run","no move","wrong move"):
            with self.subTest(fault=fault):
                s = SimpleNamespace(me=0,uid=Mock(side_effect=[23,0]),answer=Mock(),card=Mock(return_value=71),
                                    e=Mock(),public=Mock(),seat=Mock())
                s.e.waiting = ("WaitInput",7,90,-1,0)
                s.seat.earlier.return_value = s.e.waiting[:4]
                s.seat.request.return_value = self.after
                marker = ("TributeSet",1,4,23)
                cutin = ("CutinSummon",int(fault=="wrong player"),6,91 if fault=="source" else 90)
                play = [marker,("RunDialog",19,0,0)]
                if fault == "earlier":
                    play.insert(0,cutin)
                elif fault != "missing cutin":
                    play.append(cutin)
                play.append(("TributeSet",1,4,25) if fault=="uid" else marker)
                if fault == "twice":
                    play.append(marker)
                if fault == "reset":
                    play.append(("TributeReset",1,4,23))
                if fault != "no run":
                    play.append(("TributeRun",1,4,25 if fault=="wrong run" else 23))
                if fault != "no move":
                    play.append(("CardMove",8<<16 | (25 if fault=="wrong move" else 23),16393,16417))
                def advance(engine,calls,seen):
                    seen.extend(play)
                    return s.e.waiting[:4]
                with patch.object(d,"after",side_effect=advance):
                    result = next_request(s,self.before,0,90,{})
                self.assertIs(result,None if fault else self.after)
