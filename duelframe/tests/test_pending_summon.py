"""A Tribute selector and destination still belong to the hand command."""
import unittest
from collections import Counter
import pickle
from types import SimpleNamespace as Obj
from unittest.mock import Mock

from duelframe.shadow import engine as d
from duelframe.shadow.base import Lost, GRAVE, SLOTS, LOW
from duelframe.shadow.shadow import Shadow


def point(at,prompt,call):
    return Obj(cursor=at,waiting=prompt,n=1,ways=[[call]],next=0)


class PendingSummon(unittest.TestCase):
    def scenario(self,setting=False):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 1,0,0,3
        s.public = Obj(chain=[],resolving=None,activating=None,said=dict(text=18,mix=[]))
        s.want = [["PhaseChange",0,2,0,0],["CardMove",8<<16,16384,16416,43],
                  ["CardMove",8<<16,16390,16480,44],
                  ["CardMove",(5 if setting else 2)<<16,218,32772 if setting else 16388,0 if setting else 55]]
        s.asked = [dict(end=4)]
        s.e = Mock()
        s.waiting = s.e.waiting = ("WaitInput",7,18,-1,0)
        s.e.side_effect = lambda fn,p,z,*args:d.TARGET if fn=="DuelComGetCommandMask" else 4 if z==13 else 0
        s.e.slots.return_value = [(0,i,0) for i in range(5)]
        s.uid = lambda p,z,i:18 if (p,z,i)==(0,13,3) else 0
        s.card = lambda u:55
        s.whose,s.stats,s.room,s.seat = lambda n:18,Counter(),True,Obj()
        s.announced_option = lambda calls:0
        s.stack = [
            point(1,("RunDialog",4,1,0,1),("DuelDlgSetResult",0)),
            point(1,("WaitInput",2,0,2,0),("DuelComDoCommand",0,13,3,6 if setting else 4)),
            point(1,("RunDialog",3,1,0,0),("DuelDlgSetResult",1)),
            point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",0,0,0,12)),
            point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",0,3,0,12)),
            point(3,s.waiting,("DuelComDoCommand",0,2,0,12))]
        return s

    def test_rebind_restarts_at_the_command_before_the_dialog_and_both_releases(self):
        for setting in (True,False):
            s = self.scenario(setting)
            for at in (1,2,3):
                self.assertEqual(s.entry_before(at),1)
            self.assertEqual(s.ways(),[[("DuelComDoCommand",0,2,0,12)]])
            s.e.slots.return_value = [(0,0,0)]
            self.assertEqual(s.ways(),[])

    def test_special_summon_can_use_the_other_field_without_changing_the_hand_owner(self):
        s = self.scenario()
        s.want[1:3] = [["CardMove",8<<16,16385,16417,43],["CardMove",8<<16,16391,16481,44]]
        s.stack[3].ways = [[("DuelComDoCommand",1,0,0,12)]]
        s.stack[4].ways = [[("DuelComDoCommand",1,3,0,12)]]
        s.want[3] = ["CardMove",3<<16,218,16391,55]
        s.stack[1].ways = [[("DuelComDoCommand",0,13,3,2)]]
        s.stack[5].ways = [[("DuelComDoCommand",1,3,0,12)]]
        s.e.slots.return_value = [(0,3,0),(1,3,0)]
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.entry_before(3),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",0,3,0,12)])
        s.stack[3].ways = [[("DuelComDoCommand",0,0,0,12)]]
        self.assertEqual(s.entry_before(1),4)
        s.stack[3].ways = [[("DuelComDoCommand",1,0,0,12)]]
        for flags,old in ((3<<16,219),(2<<16,218),(5<<16,218)):
            s.want[3][1:3] = [flags,old]
            self.assertEqual(s.entry_before(1),4)
            self.assertIs(s.tribute_placement(),False)
            self.assertEqual(s.ways(),[])
            with self.assertRaisesRegex(Lost,"pending summon command"):
                s.run([("DuelComDoCommand",1,3,0,12)])
            s.e.respond.assert_not_called()

    def test_normal_summon_to_the_other_field_is_proved_by_the_same_summon(self):
        s = self.scenario()
        s.want[1:4] = [["CardMove",8<<16,16385,16417,43],
                      ["CardMove",8<<16,16391,16481,44],
                      ["CardMove",8<<16,16393,16545,45],
                      ["CardMove",2<<16,218,16391,55],
                      ["RunSummon",16391,0,0,55],["CutinSuccess",0,0,16,55]]
        s.stack[3:] = [point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",1,z,0,12))
                      for z in (0,3,4)]
        s.stack.append(point(4,s.waiting,("DuelComDoCommand",1,3,0,12)))
        s.cursor,s.asked[0]["end"] = 4,7
        s.e.slots.return_value = [(0,3,0),(1,3,0)]
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.entry_before(4),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        for i,k in ((5,1),(5,4),(6,1),(6,3),(6,4)):
            s.want[i][k] ^= 1
            self.assertEqual(s.entry_before(1),5)
            self.assertEqual(s.ways(),[])
            s.want[i][k] ^= 1
        s.asked[0]["end"] = 6
        self.assertEqual(s.ways(),[])
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",1,3,0,12)])
        s.e.respond.assert_not_called()

    def test_paid_normal_summon_to_other_field_waits_for_the_summon_response(self):
        s = self.scenario()
        s.want[1:4] = [["CardMove",8<<16,16385,16417,43],
                      ["CardMove",8<<16,16391,16481,44],
                      ["CardMove",8<<16,16393,16545,45],
                      ["CardMove",2<<16,218,16391,55],["RunSummon",16391,0,0,55]]
        s.stack[3:] = [point(1,("WaitInput",8,31,2,0),("DuelComDoCommand",1,z,0,12))
                      for z in (0,3,4)]
        s.stack.append(point(4,s.waiting,("DuelComDoCommand",1,3,0,12)))
        s.cursor = 4
        s.e.slots.return_value = [(0,3,0),(1,3,0)]
        ask = ["RunDialog",4,1,3]
        cell = dict(player=1,locate=3,index=0,face_up=True,card_id=55)
        board = dict(my_player=1,turn_player=0,phase=2,counts=[[0]*18 for _ in range(2)],cards=[cell])
        board["counts"][1][3] = 1
        facts = dict(ask=ask,log_at=1,log=[r[:] for r in s.want[1:]],chain=[],locked=[],
                     asking=dict(text=1,mix=[[1,170],[2,0],[1,269]]))
        frame = dict(window="RunDialog",subtype=4,board=board)
        s.asked = [dict(end=6,ask=ask,said=[dict(facts=facts,frame=frame)])]
        self.assertEqual(s.entry_before(4),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        for obj,k,bad in ((cell,"card_id",56),(cell,"locate",2),(cell,"face_up",False),
                          (board,"my_player",0),(board,"turn_player",1),(board,"phase",3),
                          (facts,"log_at",0),(facts,"log",facts["log"][:-1]),(facts,"chain",[{}]),
                          (facts["asking"],"mix",[[1,174],[2,0],[1,269]]),(facts,"ask",["RunDialog",4,1,1])):
            old,obj[k] = obj[k],bad
            self.assertEqual(s.ways(),[],k)
            obj[k] = old
        full = facts["log"]
        for start in (2,3):
            facts.update(log_at=start,log=s.want[start:6])
            self.assertEqual(s.ways(),[])
            self.assertNotEqual(s.entry_before(4),1)
        facts.update(log_at=1,log=full)
        # A future success or negation is outside the current observation.
        s.want.append(["CutinSuccess",1,0,16,56])
        self.assertEqual(s.entry_before(4),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])

    def test_either_seat_gets_the_same_summon_confirmation_text(self):
        from duelframe.shadow.ledger import paid_hand_action
        for side in (0,1):
            me = 1-side
            move = ["CardMove",2<<16,26+side,16388+me,55]
            summon = ["RunSummon",16388+me,0,0,55]
            log = [["CardMove",8<<16,16388+me,16416+me,42],move,summon]
            ask = ["RunDialog",4,1,3]
            cell = dict(player=me,locate=2,index=0,face_up=True,card_id=55)
            board = dict(my_player=me,turn_player=side,phase=4,counts=[[0]*18 for _ in range(2)],cards=[cell])
            board["counts"][me][2] = 1
            facts = dict(log=log,log_at=0,ask=ask,chain=[],locked=[],
                         asking=dict(text=1,mix=[[1,170],[2,0],[1,269]]))
            q = dict(ask=ask,end=3,said=[dict(frame=dict(window="RunDialog",subtype=4,board=board),facts=facts)])
            self.assertEqual(paid_hand_action(move,side,[summon],question=q,history=log),
                             ((side,13,0),(me,2,0),4))

    def grave(self):
        s = self.scenario()
        s.want = [["CardMove",0,26,16416,55],["CardMove",8<<16,16384,16480,43],
                  ["CardMove",3<<16,16416,49158,55],["RunSpSummon",49158,0,0,55],["CutinSuccess",0,0,5,55]]
        s.uids = [18,34,18,18,18]
        s.cursor = 2
        s.pile = lambda p,z:[18,34] if (p,z)==(0,GRAVE) else []
        s.uid = lambda p,z,i:[18,34][i] if (p,z)==(0,GRAVE) else 0
        s.e.side_effect = lambda fn,p,z,*args:d.TARGET if fn=="DuelComGetCommandMask" else 2 if z==GRAVE else 0
        stay = (1,0,GRAVE,55)
        s.seat.stays = {18:stay}
        s.arrivals = Obj(entered={1:1},by_row={2:stay})
        ask = ["RunDialog",4,1,3]
        f = dict(log=s.want,log_at=0,ask=ask,pile_refs=[[2,1]])
        s.asked = [dict(end=5,ask=ask,said=[dict(frame=dict(board=dict(my_player=1)),facts=f)])]
        s.stack[1:] = [point(1,("WaitInput",2,0,2,0),("DuelComDoCommand",0,GRAVE,1,2)),
                       point(1,("WaitInput",8,55,2,0),("DuelComDoCommand",0,0,0,12)),
                       point(1,("RunDialog",10,247,65536|18,0),("DuelDlgSetResult",1)),
                       point(2,s.waiting,("DuelComDoCommand",0,3,0,12))]
        before = s.stack[1]
        before.came,before.low = [16],bytearray(LOW)
        addr = SLOTS[GRAVE][0]
        before.low[addr:addr+4] = bytes((55,0,128,8))
        before.mind = pickle.dumps(({},dict(stays={16:stay})))
        return s

    def test_a_grave_summon_rebuilds_the_command_by_stay_across_local_rebindings(self):
        s = self.grave()
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.entry_before(2),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",0,4,0,12)])
        s.seat.stays[18] = (2,0,GRAVE,55)
        self.assertEqual(s.ways(),[])

    def test_live_grave_slot_and_pending_handle_must_both_match_the_arrival(self):
        s = self.grave()
        s.pile = lambda p,z:[18,20] if (p,z)==(0,GRAVE) else []
        s.seat.stays[20] = (2,0,GRAVE,55)
        s.uid = lambda p,z,i:[18,20][i] if (p,z)==(0,GRAVE) else 0
        s.want[2][2] += 64
        s.waiting = s.e.waiting = ("WaitInput",7,20,-1,0)
        self.assertEqual(s.ways(),[])
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",0,3,0,12)])
        s.e.respond.assert_not_called()
        s = self.grave()
        s.asked[0]["end"] = 4
        self.assertEqual(s.ways(),[])
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",0,3,0,12)])
        s.e.respond.assert_not_called()
        s.arrivals.by_row.clear()
        s.asked[0]["said"][0]["facts"].pop("pile_refs")
        self.assertIsNone(s.tribute_placement())

    def test_real_response_to_a_summon_attempt_precedes_its_possible_negation(self):
        s = self.grave()
        q = s.asked[0]
        q["end"] = 4
        packet = q["said"][0]
        counts = [[0]*18 for _ in range(2)]
        counts[0][3] = 1
        c = dict(player=0,locate=3,index=0,card_id=55,face_up=True)
        packet["frame"].update(window="RunDialog",subtype=4)
        packet["frame"]["board"].update(counts=counts,cards=[c])
        facts = packet["facts"]
        facts.update(asking=dict(text=1),log=s.want[:4],locked=[],chain=[],resolving=None,activating=None)
        s.want[4] = ["CardHappen",16385,81,11<<16,81]
        s.uids[4] = 31
        self.assertEqual(s.entry_before(1),1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        for d,k,v in ((facts,"chain",[{}]),(facts,"asking",dict(text=2)),(c,"card_id",56),
                      (c,"face_up",False),(packet["frame"],"subtype",3),(facts,"log",s.want)):
            old,d[k] = d[k],v
            self.assertEqual(s.ways(),[])
            self.assertEqual(s.entry_before(1),3)
            d[k] = old

    def test_a_different_grave_copy_or_command_is_not_the_same_route(self):
        for reason in ("saved","slot","entry","address","position","choice","holder","interval"):
            s = self.grave()
            if reason=="saved": s.stack[1].mind = pickle.dumps(({},dict(stays={16:(7,0,GRAVE,55)})))
            if reason=="slot": s.stack[1].low[SLOTS[GRAVE][0]+3] = 7
            if reason=="entry": s.stack[1].came[0] = 14
            if reason=="address": s.stack[1].ways = [[("DuelComDoCommand",0,GRAVE,2,2)]]
            if reason=="position": s.stack[3].ways = [[("DuelDlgSetResult",0)]]
            if reason=="choice": s.stack[3].waiting = ("RunDialog",10,247,65536|20,0)
            if reason=="holder": s.uids[3] = 20
            if reason=="interval": s.asked[0]["end"] = 4
            self.assertEqual(s.entry_before(1),3,reason)

    def test_do_not_cross_a_different_player_command_or_payment(self):
        for wrong in (("DuelComDoCommand",1,13,3,4),("DuelComDoCommand",0,13,3,6),
                      ("DuelComDoCommand",0,13,2,4),("DuelComDoCommand",0,15,3,4)):
            s = self.scenario()
            s.stack[1].ways = [[wrong]]
            self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[2].waiting = ("RunDialog",3,1,0,1)
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.want[2][1] = 0
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[4].ways = [[("DuelComDoCommand",0,5,0,12)]]
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.stack[2].next = 1
        self.assertEqual(s.entry_before(1),4)
        s = self.scenario()
        s.asked[0]["end"] = 3
        self.assertEqual(s.entry_before(1),4)

    def test_cached_destination_loses_its_target_mask(self):
        s = self.scenario()
        calls, = s.ways()
        s.e.side_effect = lambda *args:0
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run(calls)
        s.e.respond.assert_not_called()
        s.e.step.assert_not_called()

    def test_cached_placement_cannot_bind_a_different_copy_with_the_same_name(self):
        for setting in (True,False):
            s = self.scenario(setting)
            s.uid = lambda *args:20
            self.assertEqual(s.ways(),[])
            with self.assertRaisesRegex(Lost,"pending summon command"):
                s.run([("DuelComDoCommand",0,2,0,12)])
            s.e.respond.assert_not_called()
            s.e.step.assert_not_called()

    def test_cached_destination_must_still_match_the_current_interval(self):
        s = self.scenario()
        with self.assertRaisesRegex(Lost,"pending summon command"):
            s.run([("DuelComDoCommand",0,0,0,12)])
        s.e.respond.assert_not_called()
        s.asked[0]["end"] = 3
        self.assertIs(s.tribute_placement(),False)
        self.assertEqual(s.ways(),[])
        s.asked[0]["end"] = 4
        s.public.resolving = 1
        self.assertIsNone(s.tribute_placement())
