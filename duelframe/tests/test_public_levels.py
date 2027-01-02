"""A face-up monster can leave before the next actionable prompt."""
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from duelframe.shadow import engine as d
from duelframe.shadow import values
from duelframe.live.player import Frames
from duelframe.shadow.shadow import Shadow


class LevelChanges(unittest.TestCase):
    def test_repeated_level_changes_need_the_same_target_and_a_unique_delta(self):
        s = Shadow.__new__(Shadow)
        bounds = 3<<24 | 1<<20 | 1<<16
        s.him,s.me,s.next = 0,1,0
        s.waiting = ("RunDialog",13,218,bounds,0)
        s.asked = [dict(ask=["WaitInput",1,0,-1])]
        s.public = SimpleNamespace(resolving=1)
        s.e = Mock(return_value=1)
        s.e.waiting = s.waiting
        s.e.basic.return_value = [0]*9+[5]
        s.uid,s.card = lambda *slot:15,lambda u:91
        card = dict(player=1,locate=5,index=0,card_id=91,face_up=True,level=11)
        board = dict(turn_player=1,phase=0,cards=[card])
        link = dict(player=0,card=71,effect=11,targets=[dict(slot=(1,5,0),uid=15)])
        rows = [["ChainEnd",0,3,1,71],["CardHappen",16388,71,11<<16,71],
                ["CardLockon",1,5,0,0],["ChainSet",0,2,1,71],["ChainRun",0,2,1,71],
                ["ChainStep",0,2,0,71],["ChainEnd",0,2,1,71],
                ["TurnChange",1,0,0,0],["PhaseChange",1,0,0,0]]
        with patch.object(values,"receipt",return_value=(link,board,rows)), \
                patch.object(values,"verified",side_effect=lambda s,l,c,x:c):
            self.assertEqual(values.target_level(s,bounds),[("DuelDlgSetResult",3)])
            with patch.dict(card,level=9):
                self.assertFalse(values.target_level(s,bounds))
            with patch.dict(card,level=7):
                self.assertEqual(values.target_level(s,bounds),[("DuelDlgSetResult",1)])
            rows[2][2] = 4
            self.assertFalse(values.target_level(s,bounds))

    def setUp(self):
        e = Mock(return_value=1)
        e.card.return_value = 710
        self.seat = d.Seat(e,d.Public(e),0,"test")
        self.seat.told = 12
        self.initial = dict(face_up=True,player=1,locate=3,index=0,level=4,rank=0,card_id=710)
        self.seat.visible = {43:self.initial}
        self.seat.menu = Mock(return_value=(1,[],None))
        self.seat.facts = Mock(side_effect=lambda *args:{})
        self.seat.ahead = Mock(return_value={})
        self.seat.prompt = ("WaitInput",1,0,0)
        self.seat.board = Mock(side_effect=lambda:dict(cards=list(self.seat.visible.values())))
        self.seat.request(False)
        self.sample = [12,1,3,1,710,4,1]

    def end(self):
        self.seat.note("ChainEnd",257,3,43<<16 | 1)

    def summon(self, origin, ids=(43,43,43)):
        s = self.seat
        cell = 3<<14 | 3<<1 | 1
        s.note("CardMove",3<<16 | ids[0],origin,cell)
        s.note("RunSpSummon",cell,ids[1],0)
        s.note("CutinSuccess",1,ids[2],4)
        s.request(False)
        s.note("ChainEnd",257,origin>>1 & 31,43<<16 | 1)
        s.visible = {43:dict(self.initial,level=1)}
        s.request(False)

    def test_capture_rejects_a_namesake_in_any_summon_callback(self):
        for ids in ((45,43,43),(43,45,43),(43,43,45),(45,45,45)):
            self.setUp()
            self.seat.visible[45] = dict(self.initial,locate=2)
            self.summon(27,ids)
            self.assertFalse(self.seat.level_changes)
            self.assertIsNone(self.seat.summoning)

    def test_self_summon_observes_the_new_cell_and_retains_the_old_link(self):
        for source in (1<<14 | 9<<1 | 1, 1<<14 | 6<<6 | d.HAND<<1 | 1):
            self.setUp()
            self.summon(source)
            rows = list(self.seat.log)
            q = self.seat.request(True)
            sample = [15,*self.sample[1:]]
            self.assertEqual(q["facts"]["level_changes"],[sample])
            self.assertNotIn("level_changes",d.service_frame(q)["facts"])
            sh = Shadow.__new__(Shadow)
            sh.him,sh.want = 1,[None]*12
            self.assertEqual(sh.observed_levels(rows,[sample]),{15:tuple(sample[1:])})
            for i,k,wrong in ((0,1,0),(0,2,source^1),(0,3,7),(1,1,16391),(2,4,711),(3,2,5)):
                prior,rows[i][k] = rows[i][k],wrong
                with self.assertRaises(ValueError):
                    sh.observed_levels(rows,[sample])
                rows[i][k] = prior

    def test_grave_effect_can_change_the_level_of_a_different_summoned_monster(self):
        sh = Shadow.__new__(Shadow)
        sh.him,sh.me,sh.next,sh.cursor = 1,0,0,5
        sh.want = [["ChainRun",257,d.GRAVE,1,71],["ChainStep",257,d.GRAVE,0,71],
                   ["CardMove",3<<16,27,49161,73],["RunSpSummon",49161,0,0,73],
                   ["CutinSuccess",1,0,132,73],["ChainEnd",257,d.GRAVE,1,71]]
        sh.uids = [19,0,17,17,17]
        sh.asked = [dict(end=6)]
        link = dict(uid=19,player=1,zone=d.GRAVE,number=1,state=1,card=71)
        sh.public = SimpleNamespace(resolving=1,chain=[link])
        sh.card = {17:73,19:71}.get
        sh.uid = lambda p,z,i:17 if (p,z,i)==(1,4,0) else 0
        sh.e = Mock(return_value=1)
        sh.e.waiting = sh.waiting = ("RunDialog",3,1,17,1)
        sh.e.dialog.return_value = dict(mix=[[1,463],[5,73]])
        sh.e.basic.return_value = [0]*9+[4]
        def apply(engine,calls,seen,*,stop_at):
            seen.append(("ChainEnd",257,d.GRAVE,19<<16|1))
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=apply), \
                patch.object(values,"material_rank",return_value=4):
            self.assertEqual(sh.summoned_level(17,sh.want[5:],rank=True),[("DuelDlgSetResult",1)])
            self.assertIsNone(sh.summoned_level(17,sh.want[5:]))
            for i in (0,2,3,4):
                with patch.object(sh,"uids",sh.uids[:i]+[77]+sh.uids[i+1:]):
                    self.assertIsNone(sh.summoned_level(17,sh.want[5:],rank=True))

    def test_moved_source_checks_all_three_local_summon_ids_and_the_original_link(self):
        self.summon(27)
        sh = Shadow.__new__(Shadow)
        sh.him,sh.me,sh.next,sh.cursor = 1,0,0,3
        sh.want,sh.uids = self.seat.log,[15,15,15]
        sh.asked = [dict(end=4,level_changes={3:(1,3,1,710,4,1)})]
        link = dict(uid=15,player=1,zone=d.HAND,number=1,state=1,card=710)
        sh.public = SimpleNamespace(resolving=1,chain=[link])
        sh.card = lambda uid:710
        sh.uid = lambda p,z,i:15 if (p,z,i)==(1,3,0) else 0
        sh.e = Mock(return_value=1)
        sh.e.waiting = sh.waiting = ("RunDialog",3,1,15,1)
        sh.e.dialog.return_value = dict(mix=[[1,463],[5,710]])
        def apply(engine,calls,seen):
            seen.extend([("ChainEnd",257,d.HAND,15<<16 | 1),("RunDialog",4,1,0)])
            return seen[-1]
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=apply) as run:
            sh.e.basic.side_effect = [[0]*9+[4],[0]*9+[1]]
            self.assertEqual(sh.resolved_level(),[("DuelDlgSetResult",1)])
            for i in range(3):
                sh.uids[i] = 17
                self.assertFalse(sh.resolved_level())
                sh.uids[i] = 15
            link["zone"] = 3
            self.assertFalse(sh.resolved_level())
            run.assert_called_once()

    def test_unarmed_level_is_told_once_without_the_game_identifier(self):
        s = self.seat
        self.end()
        s.note("HandShuffle",1,0,0)
        s.visible = {43:dict(self.initial,level=1)}
        self.assertIsNone(s.request(False)["facts"])
        s.visible = {}
        s.note("PhaseChange",1,3,0)
        first = s.request(True)
        self.assertEqual(first["facts"]["level_changes"],[self.sample])
        self.assertNotIn("level_changes",s.request(True)["facts"])

    def test_disappearing_or_different_object_does_not_supply_a_sample(self):
        for changed in (dict(level=4),dict(level=0),dict(face_up=False),dict(player=0),
                        dict(card_id=711),dict(locate=4),dict(index=1),dict(rank=4)):
            self.setUp()
            self.end()
            self.seat.visible = {43:{**self.initial,"level":1,**changed}}
            self.assertNotIn("level_changes",self.seat.request(True)["facts"])

    def test_frame_boundary_keeps_the_journal_and_filters_the_sdk_post(self):
        self.end()
        s = self.seat
        s.visible = {43:dict(self.initial,level=1)}
        q = s.request(True)
        posted = Frames(lambda x:x).post(q)
        self.assertEqual(q["facts"]["level_changes"],[self.sample])
        self.assertNotIn("level_changes",posted["facts"])
        self.assertEqual(posted["facts"],d.service_frame(q)["facts"])
        self.assertEqual(posted["frame"],q["frame"])
        self.assertIs(d.service_frame(posted),posted)

    def test_same_uid_cannot_cross_a_move_or_an_earlier_resolution(self):
        for lost in (False,True):
            self.setUp()
            self.end()
            if lost:
                self.seat.note("TurnChange",0,0,0)
            self.seat.visible = {43 if lost else 45:dict(self.initial,level=1)}
            self.assertNotIn("level_changes",self.seat.request(True)["facts"])
        for moved in (True,False):
            self.setUp()
            s = self.seat
            if moved:
                s.note("CardMove",43,16391,16417)
                s.note("CardMove",43,16417,16391)
            else:
                self.end()
            self.end()
            s.visible = {43:dict(self.initial,level=1)}
            self.assertNotIn("level_changes",s.request(True)["facts"])

    def test_chain_offset_terminal_and_conflicting_metadata(self):
        s = self.seat
        self.end()
        s.visible = {43:dict(self.initial,level=1)}
        s.request(False)
        end = s.terminal(1,1)
        self.assertEqual(end["level_changes"],[self.sample])
        sh = Shadow.__new__(Shadow)
        sh.him,sh.want = 1,[None]*12
        self.assertEqual(sh.observed_levels(end["log"],[self.sample]),{12:tuple(self.sample[1:])})
        for i,value in enumerate([11,0,4,2,711,1,4]):
            bad = self.sample.copy()
            bad[i] = value
            with self.assertRaises(ValueError):
                sh.observed_levels(end["log"],[bad])
        for bad in ([self.sample,self.sample],[[12,1]],[[True,*self.sample[1:]]]):
            with self.assertRaises(ValueError):
                sh.observed_levels(end["log"],bad)

    def test_choose_the_monster_whose_level_the_public_resolution_changed(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.stats,s.room = 1,0,Counter(),True
        s.want,s.cursor,s.next = [["ChainEnd",257,3,1,710]],0,0
        s.asked = [dict(end=1,level_changes={0:(1,3,1,710,4,8)})]
        source,other = (1,3,0),(1,2,0)
        offered = {slot:slot for slot in (other,source)}
        target = dict(uid=23,slot=other)
        link = dict(uid=15,player=1,zone=3,number=1,state=1,card=710,targets=[target])
        s.public = SimpleNamespace(chain=[link],resolving=1,locked=[],said=dict(text=392,mix=[]))
        s.waiting = ("WaitInput",9,710,0,1)
        s.card = Mock(return_value=710)  # same print, different objects
        s.uid = lambda p,z,i:15 if z == 3 else 23
        s.whose = Mock(return_value=0)
        s.picked = Mock(return_value=[])
        s.e = Mock(side_effect=lambda fn,*rest:d.TARGET if fn == "DuelComGetCommandMask" else 1)
        s.e.slots.return_value = [other,source]
        expected = [("DuelComDoCommand",1,3,0,12)]
        def apply(engine,calls,seen):
            self.assertEqual(calls,expected)
            seen.extend([("ChainEnd",257,3,15<<16 | 1),("RunDialog",4,1,0)])
            return seen[-1]
        def levels(*values):
            s.e.basic.side_effect = [[0]*9+[v] for v in values]
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=apply) as run:
            levels(4,8,8,8)
            self.assertEqual(s.ways(),[expected])
            run.assert_called_once()
            for values in ((4,7), (5,), (4,8,4), (4,8,8,4)):
                levels(*values)
                self.assertFalse(s.resolved_level(offered))
            for key,wrong in (("uid",15),("slot",source)):
                levels(4)
                with patch.dict(target,{key:wrong}):
                    self.assertFalse(s.resolved_level(offered))
            for slots in ({source:source}, {**offered,(1,1,0):(1,1,0)}):
                levels(4)
                self.assertFalse(s.resolved_level(slots))
            for changed in (dict(locked=[1]),dict(said=None),dict(said=dict(text=393,mix=[]))):
                levels(4)
                with patch.dict(vars(s.public),changed):
                    self.assertFalse(s.resolved_level(offered))
            self.assertEqual(run.call_count,3)

    def test_numeric_level_uses_the_resolving_monster_not_the_largest_change(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.stats,s.room = 1,0,Counter(),True
        s.want,s.cursor,s.next = [["ChainEnd",257,3,1,710]],0,0
        target = dict(uid=15,slot=(1,3,0))
        active = dict(number=1,state=1,card=710,uid=15,zone=3,player=1,targets=[target])
        s.public = SimpleNamespace(chain=[active],resolving=1,locked=[],activating=None)
        s.uid = lambda p,z,i:15 if (p,z,i)==(1,3,0) else 0
        s.card = lambda uid:710
        s.whose = lambda n:0
        s.asked = [dict(end=1,level_changes={0:(1,3,1,710,4,3)})]
        s.e = Mock(return_value=1)
        s.waiting = s.e.waiting = ("RunDialog",13,362,0x211011b,1)
        s.shown_ = Mock(return_value={(1,3):(4,3),(1,5):(8,6)})
        def finish(engine,calls,seen):
            self.assertEqual(calls,[("DuelDlgSetResult",1)])
            seen.extend([("ChainEnd",257,3,15<<16 | 1),("RunDialog",4,1,0)])
            return seen[-1]
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=finish) as run:
            s.e.basic.side_effect = [[0]*9+[4],[0]*9+[3]]
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.shown_.assert_not_called()
            run.assert_called_once()
            # A different instance, a non-self target and a stale range
            # must not suppress the other numbers on the menu.
            s.e.basic.side_effect = None
            s.e.basic.return_value = [0]*9+[4]
            for key,value in (("uid",23),("slot",(1,4,0))):
                with patch.dict(target,{key:value}):
                    self.assertFalse(s.resolved_level())
            with patch.dict(active,targets=[target,target]):
                self.assertFalse(s.resolved_level())
            with patch.object(s.e,"waiting",None):
                self.assertFalse(s.resolved_level())
            with patch.dict(s.asked[0],level_changes={0:(1,3,1,710,4,1)}):
                self.assertFalse(s.resolved_level())
            run.assert_called_once()
            # The verified action has to produce the actual final level.
            self.assertFalse(s.resolved_level())
            self.assertEqual(run.call_count,2)

        s.tuned = Mock(return_value=0)
        s.paid_count = Mock(return_value=0)
        s.counter_quantity = Mock(return_value=None)
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(
                d,"after",side_effect=ValueError("inconclusive")) as failed:
            self.assertCountEqual(s.ways(),[[("DuelDlgSetResult",i)] for i in (1,2)])
            failed.assert_called_once()

    def test_named_dialog_must_refer_to_the_resolving_instance(self):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.stats,s.room = 1,0,Counter(),True
        s.want,s.cursor,s.next = [["ChainEnd",257,3,1,710]],0,0
        link = dict(uid=15,player=1,zone=3,number=1,state=1,card=710,targets=[])
        s.public = SimpleNamespace(chain=[link],resolving=1,locked=[],said=None,activating=None)
        s.card = lambda uid: 710
        s.uid = lambda p,z,i: 15 if (p,z,i)==(1,3,0) else 23
        s.whose = lambda at: 0
        s.shown_draw_slot = lambda: None
        s.own_activation_cost = lambda *args: None
        s.e = Mock(return_value=1)
        def apply(engine,calls,seen):
            self.assertEqual(calls,[("DuelDlgSetResult",1)])
            seen.extend([("ChainEnd",257,3,15<<16 | 1),("RunDialog",4,1,0)])
            return seen[-1]
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=apply) as run:
            for word,property_name,offset in ((463,"level_changes",9),(724,"race_changes",6)):
                sample = (1,3,1,710,8,1)
                s.asked = [{"end":1,property_name:{0:sample}}]
                s.waiting = s.e.waiting = ("RunDialog",3,1,15,1)
                mix = [[1,word],[d.INS_CARD,710]]
                s.e.dialog.return_value = dict(mix=mix)
                s.e.basic.side_effect = [[0]*offset+[8],[0]*offset+[1]]
                self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
                run.assert_called_once()
                run.reset_mock()
                s.e.basic.side_effect = None
                s.e.basic.return_value = [0]*offset+[8]
                for dialog in ([[1,word],[d.INS_CARD,711]], [[1,word]], [[1,word],[5,710],[8,3]], [[1,42],[5,710]]):
                    s.e.dialog.return_value = dict(mix=dialog)
                    self.assertFalse(s.resolved_change(race=word==724))
                s.e.dialog.return_value = dict(mix=mix)
                s.e.waiting = ("RunDialog",3,1,23,1)
                self.assertFalse(s.resolved_change(race=word==724))
                s.waiting = s.e.waiting
                self.assertFalse(s.resolved_change(race=word==724))
                run.assert_not_called()

    def test_race_is_local_and_follows_only_the_same_public_monster(self):
        for change, accepted in (({}, True), (dict(face_up=False), False), (dict(locate=2), False),
                                 (dict(card_id=711), False), (dict(player=0), False)):
            self.setUp()
            s = self.seat
            s.face_types = {43:25}
            self.end()
            s.visible = {43:dict(self.initial,**change)}
            s.face_types = {43:18}
            s.request(False)
            frame = s.request(True)
            if accepted:
                self.assertEqual(frame["facts"]["race_changes"], [[12,1,3,1,710,25,18]])
                self.assertNotIn("race_changes", Frames(lambda x:x).post(frame)["facts"])
                self.assertEqual(frame["facts"]["race_changes"], [[12,1,3,1,710,25,18]])
            self.assertEqual("race_changes" in frame["facts"], accepted)
            self.assertNotIn("race_changes", s.request(True)["facts"])

    def test_race_change_survives_terminal_and_is_checked_against_the_resolution(self):
        s = self.seat
        s.face_types = {43:25}
        self.end()
        s.face_types = {43:18}
        s.request(False)
        terminal = s.terminal(1,1)
        self.assertEqual(terminal["race_changes"],[[12,1,3,1,710,25,18]])
        sh = Shadow.__new__(Shadow)
        sh.him,sh.me,sh.want,sh.next,sh.cursor = 1,0,[None]*12,0,12
        values = sh.observed_changes(terminal["log"],terminal["race_changes"],race=True)
        for change in ([12,1,3,1,710,0,18], [12,1,3,1,710,25,26], [12,1,3,1,710,18,18], [12,1,3,2,710,25,18]):
            with self.assertRaises(ValueError):
                sh.observed_changes(terminal["log"],[change],race=True)
        sh.want.extend(terminal["log"])
        sh.asked = [dict(end=13,race_changes=values)]
        sh.public = SimpleNamespace(resolving=1,chain=[dict(uid=15,player=1,zone=3,number=1,state=1,card=710)])
        sh.stats,sh.room = Counter(),True
        sh.uid,sh.card,sh.whose = Mock(return_value=15),Mock(return_value=710),Mock(return_value=0)
        sh.waiting, sh.e = ("RunDialog",3,724,0,1), Mock(return_value=1)
        def apply(engine,calls,seen):
            self.assertEqual(calls,[("DuelDlgSetResult",1)])
            seen.extend([("ChainEnd",257,3,15<<16 | 1),("RunDialog",4,1,0)])
            return seen[-1]
        with patch.object(d,"aside",return_value=nullcontext()), patch.object(d,"after",side_effect=apply):
            sh.e.basic.side_effect = [[0]*6+[25],[0]*6+[18]]
            self.assertEqual(sh.ways(),[[("DuelDlgSetResult",1)]])
            def next_trigger(engine,calls,seen):
                seen.extend([("ChainEnd",257,3,15<<16 | 1),("CardUpdate",0,0,0),
                             ("RunDialog",5,0,0),("RunDialog",0,403,1),("RunList",1,39,0)])
                return seen[-1]
            with patch.object(d,"after",side_effect=next_trigger):
                sh.e.waiting = ("RunList",1,39,0,1)
                sh.e.basic.side_effect = [[0]*6+[25],[0]*6+[18]]
                self.assertEqual(sh.ways(),[[("DuelDlgSetResult",1)]])
                sh.e.waiting = ("RunList",1,39,0,0)
                sh.e.basic.side_effect = [[0]*6+[25],[0]*6+[18]]
                self.assertFalse(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [[0]*6+[25],[0]*6+[19]]
            self.assertFalse(sh.resolved_change(race=True))
            sh.asked[0]["level_changes"] = {12:(1,3,1,710,4,8)}
            before = [0]*6+[25,0,0,4]
            after = [0]*6+[18,0,0,8]
            sh.e.basic.side_effect = [before,after]
            self.assertTrue(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [before,after[:-1]+[4]]
            self.assertFalse(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [before[:-1]+[1]]
            self.assertFalse(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [[0]*6+[25]]
            self.assertFalse(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [before]
            sh.waiting = ("RunDialog",3,463,0,1)
            self.assertFalse(sh.resolved_change(race=True))
            sh.e.basic.side_effect = [before,[0]*6+[25,0,0,8]]
            self.assertFalse(sh.resolved_level())
            sh.e.basic.side_effect = [before,after]
            self.assertTrue(sh.resolved_level())

    def test_matching_level_requires_the_exact_live_instance_and_resolution(self):
        self.end()
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.stats,s.room = 1,0,Counter(),True
        s.want,s.cursor,s.next = [None]*12+self.seat.log+[["HandShuffle",1,0,0,0]],12,0
        s.asked = [dict(end=14,level_changes={12:tuple(self.sample[1:])})]
        link = dict(uid=15,player=1,zone=3,number=1,state=1,card=710)
        s.public = SimpleNamespace(chain=[link],resolving=1)
        s.card = Mock(return_value=710)
        s.uid = Mock(return_value=15)
        s.e = Mock(return_value=1)
        s.whose = Mock(return_value=0)
        s.waiting = ("RunDialog",3,463,0,1)
        def advance(engine,calls,seen):
            self.assertEqual(calls,[("DuelDlgSetResult",1)])
            seen.extend([("ChainEnd",257,3,15<<16 | 1),("HandShuffle",1,0,0),("RunDialog",4,1,3)])
            return seen[-1]
        with patch.object(d,"aside",return_value=nullcontext()),patch.object(d,"after",side_effect=advance):
            s.e.basic.side_effect = [[0]*9+[4],[0]*9+[1]]
            self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
            s.e.basic.side_effect = [[0]*9+[4],[0]*9+[2]]
            self.assertFalse(s.resolved_level())
            s.public.chain.append(dict(number=2,state=1))
            self.assertFalse(s.resolved_level())
            s.public.chain.pop()
            s.asked[0]["end"] = 13
            s.e.basic.side_effect = [[0]*9+[4]]
            self.assertFalse(s.resolved_level())
            s.asked[0]["end"] = 14
            s.want[-1][1] = 0
            s.e.basic.side_effect = [[0]*9+[4]]
            self.assertFalse(s.resolved_level())
            s.want[-1][1] = 1
            def reversed_events(engine,calls,seen):
                result = advance(engine,calls,seen)
                seen[0],seen[1] = seen[1],seen[0]
                return result
            s.e.basic.side_effect = [[0]*9+[4]]
            with patch.object(d,"after",side_effect=reversed_events):
                self.assertFalse(s.resolved_level())
            def interrupted(engine,calls,seen):
                seen.append(("ChainStep",257,3,710))
                return advance(engine,calls,seen)
            s.e.basic.side_effect = [[0]*9+[4],[0]*9+[1]]
            with patch.object(d,"after",side_effect=interrupted):
                self.assertFalse(s.resolved_level())
            link["uid"] = 17
            self.assertFalse(s.resolved_level())
