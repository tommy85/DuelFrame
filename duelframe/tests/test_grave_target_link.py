"""A public grave promotion ties one committed selection to the next placement."""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from duelframe.live.roomstate import FACE, GRAVE, Room
from duelframe.live.table import Seat, Table
from duelframe.shadow import engine as d
from duelframe.shadow.trigger import selected_grave


def position(p, z, i=0):
    return p | z << 8 | i << 16


class GraveTargetLink(unittest.TestCase):
    def start(self, p=0):
        t = Table("fixture",display=Mock())
        t.me = p
        room = t.room = Room(p)
        t.public = d.Public(room)
        t.seat = Seat(room, t.public, p, "fixture")
        source = 34+p
        self.p, self.source = p, source
        self.before = before = (40+p, 42+p, 46+p, 48+p)
        self.target = before[1]
        room.s.info.update(turn=2, phase=2, player=p)
        room.s.place[p, GRAVE]["count"] = len(before)
        room.s.place[p, 4]["count"] = 1
        room.s.order = [dict(pos=position(p,GRAVE,i), uid=u) for i,u in enumerate(before)]
        room.s.order.append(dict(pos=position(p,4),uid=source))
        codes = [60, 60, 60, 70]
        room.s.cards = [dict(id=mid,uid=uid,flags=FACE) for mid,uid in zip([*codes,90],[*before,source])]
        room.names = dict(itemMax=1,listType=6,selMin=1,selMax=1,itemUids=[before[1]],itemIds=[60],
                          itemFrom=[GRAVE],itemMsg=[],itemAttributes=[],itemTargetUids=[])
        t.seat.stays = {u:(i+1,p,GRAVE,codes[i]) for i,u in enumerate(before)}
        t.seat.told = 22
        t.public.event("CardHappen",16392+p,90,7 << 16 | source)
        counts = [[0]*18 for _ in range(2)]
        counts[p][4], counts[p][GRAVE] = 1,len(codes)
        cards = [dict(player=p,locate=GRAVE,index=i,card_id=mid,face_up=True) for i,mid in enumerate(codes)]
        cards.append(dict(player=p,locate=4,index=0,card_id=90,face_up=True))
        board = dict(my_player=p,turn=2,turn_player=p,phase=2,counts=counts,cards=cards)
        choice = dict(api="list",args=[0],candidate_slot=[p,GRAVE,1],card_id=60)
        frame = dict(board=board,window="RunList",subtype=6,choices=[choice],
                     selection=dict(min=1,max=1,count=1,multi=False,picked=[]))
        facts = dict(ask=["RunList",p,6,0],log_at=21,log=[["CardHappen",16392+p,90,7 << 16,90]],
                     chain=[],locked=[],resolving=None,
                     activating=dict(player=p,zone=4,now=[p,4,0],card=90,effect=7))
        self.q = dict(seq=17,frame=frame,facts=facts)
        self.rows = [["CardLockon",p,784,0,0],["ChainSet",257*p,4,1,90]]
        self.check = Mock(return_value=dict(rows=self.rows,entry=2))
        t.remember_target(self.q,0,self.check)
        self.assertIsNotNone(t.selected_target)
        return t

    def previous(self, t, duplicate=True):
        p = self.p
        order = t.room.s.order
        order[3]["uid"] = self.target
        if not duplicate:
            order[1]["uid"],order[2]["uid"] = self.before[2:]
        t.room.changed()
        t.happen("ChainRun",p*257,4,self.source << 16 | 1,p)
        t.happen("ChainStep",p*257,4,90,p)

    def test_same_copy_for_both_seats_without_mutating_the_packet_cache(self):
        for p in (0,1):
            for duplicate in (False,True):
                t = self.start(p)
                self.previous(t,duplicate)
                initial = deepcopy(t.room.s.order)
                list(t.ask("RunDialog",10,247,65536+self.target,p))
                self.check.assert_called_once_with(17)
                self.assertEqual(t.seat.log[:2], self.rows)
                self.assertEqual(t.seat.pile_refs,[[22,2]])
                self.assertIsNone(t.public.activating)
                self.assertEqual(t.public.chain[0]["targets"],[dict(slot=(p,GRAVE,3),uid=self.target)])
                self.assertEqual([t.room.at(p,GRAVE,i) for i in range(4)],
                                 [self.before[0],self.before[2],self.before[3],self.target])
                self.assertEqual(t.room.s.order, initial)
                self.assertEqual(t.transport["restored grave targets"],1)
                self.assertEqual([c.args[0][0] for c in t.display.call_args_list],
                                 ["CardLockon","ChainSet","ChainRun","ChainStep"])
                self.assertIsNone(t.selected_target)

    def test_raw_chain_uid_must_match_even_for_the_same_print(self):
        t = self.start()
        t.room.s.cards.append(dict(uid=36,id=90,flags=FACE))
        t.room.changed()
        t.happen("ChainRun",0,4,36 << 16 | 1,0)
        self.assertIsNone(t.selected_target)
        self.assertEqual(t.display.call_args.args[0], ["ChainRun",0,4,1,90])
        self.check.assert_not_called()

    def test_unrelated_duplicate_move_or_conflicting_zone_prevents_projection(self):
        for action in ("duplicate","other zone","absent","cached name","source","other"):
            t = self.start()
            self.previous(t)
            if action == "duplicate":
                t.room.s.order[1]["uid"] = self.before[2]
            if action == "other zone":
                t.room.s.order.append(dict(pos=position(0,2),uid=self.before[3]))
            if action in ("absent","cached name"):
                t.room.s.cards.pop(3)
                if action == "cached name":
                    t.room.s.shown[self.before[3]] = 70
            if action == "source":
                t.room.s.order[1]["uid"] = self.source
            if action == "other":
                t.seat.stays.pop(self.before[3])
            t.room.changed()
            list(t.ask("WaitInput",7,self.target,-1,0))
            self.assertFalse(t.public.chain,action)
            self.check.assert_not_called()
            self.assertEqual([c.args[0][0] for c in t.display.call_args_list],["ChainRun","ChainStep"])

    def test_no_repair_on_a_different_placement_or_missing_independent_proof(self):
        for kind in ("owner","wrong instance","wrong zone","no link","other prompt","no check","old turn",
                     "other arrival","real target","count","before","other link","missing activation","cost"):
            with self.subTest(reason=kind):
                t = self.start()
                self.previous(t)
                arg = self.target
                if kind == "owner": t.me = 1
                if kind == "wrong instance": arg = self.before[0]
                if kind == "wrong zone": t.public.activating["zone"] += 1
                if kind == "no link": t.public.resolving = None
                if kind == "other prompt": arg = 0
                if kind == "no check": self.check.return_value = None
                if kind == "old turn": t.room.s.info["turn"] += 1
                if kind == "other arrival": self.check.return_value["entry"] += 1
                if kind == "real target": t.happen("CardLockon",0,784,0,0)
                if kind == "count": t.room.s.place[0,GRAVE]["count"] -= 1
                if kind == "before":
                    t.room.s.order[0]["uid"] = self.before[2]
                    t.room.changed()
                if kind == "other link": t.seat.log[0][3] = 2
                if kind == "missing activation": t.public.activating = None
                if kind == "cost": t.seat.log.insert(0, ["CardMove",0,0,32,20])
                prior = deepcopy(t.seat.log)
                t.restore_target("WaitInput",7,arg,0)
                self.assertEqual(t.seat.log,prior)
                self.assertFalse(t.public.chain)
                self.assertFalse(t.transport["restored grave targets"])

    def test_incomplete_or_contradictory_selection_is_not_armed(self):
        for kind in ("mixed","other item","not offered","multiple","top","hidden","stale"):
            t = self.start()
            if kind == "mixed": t.room.names["itemUids"][0] = self.before[2]
            if kind == "other item": t.room.names["itemFrom"][0] = d.HAND
            if kind == "not offered": self.q["frame"]["choices"][0]["args"] = [2]
            if kind == "multiple": self.q["frame"]["selection"]["max"] = 2
            if kind == "top": self.q["frame"]["choices"][0]["candidate_slot"][2] = 3
            if kind == "hidden": self.q["frame"]["board"]["cards"][1]["face_up"] = False
            if kind == "stale": t.seat.stays.pop(self.target)
            t.remember_target(self.q,0,self.check)
            self.assertIsNone(t.selected_target,kind)
        self.assertIsNone(selected_grave(self.q,0,False))
