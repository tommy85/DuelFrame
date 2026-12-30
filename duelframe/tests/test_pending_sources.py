"""Simultaneous triggers can span our own trigger and target prompts."""
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest.mock import Mock,patch
import unittest

from duelframe.shadow import targets
from duelframe.shadow.shadow import Shadow


class PendingSources(unittest.TestCase):
    def group(self,*,target=False):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,1,0
        s.public = Obj(chain=[],resolving=None,activating=None,locked=[])
        s.want = [["ChainEnd",0,3,1,82],["CardHappen",16392,90,11<<16,90]]
        counts = [[0]*18 for _ in (0,1)]
        counts[0][4] = counts[1][2] = counts[1][16] = 1
        board = dict(my_player=0,turn=1,turn_player=0,phase=2,counts=counts,cards=[
            dict(player=p,locate=z,index=0,face_up=True,card_id=m)
            for p,z,m in ((0,4,90),(1,2,91),(1,16,92 if target else 91))])
        ask = ["RunList",0,39,0]
        choices = [dict(api="list",args=[0],candidate_slot=[0,4,0],card_id=90,text_id=10<<16|90),
                   dict(api="pass",args=[])]
        prior = deepcopy(board)
        if target:
            prior["counts"][1][13] = 1
            prior["counts"][1][16] = 0
            prior["cards"].pop()
        frame = dict(window="RunList",subtype=39,choices=choices,board=prior)
        facts = dict(ask=ask,log_at=0,log=s.want[:1],chain=[],locked=[],said=dict(text=403,mix=[]))
        s.asked = [dict(ask=ask,end=1,said=[dict(frame=frame,facts=facts)])]
        chain = [dict(number=1,player=0,zone=4,card=90,effect=11,state=0,now=[0,4,0],targets=[])]
        if target:
            ask = ["WaitInput",9,90,0]
            frame = dict(window="WaitInput",subtype=9,board=deepcopy(prior),choices=[dict(api="target",args=[1,2,0,12])])
            active = dict(player=0,zone=4,card=90,effect=11,now=[0,4,0])
            facts = dict(ask=ask,log_at=1,log=s.want[1:2],activating=active,chain=[],locked=[])
            s.asked.append(dict(ask=ask,end=2,said=[dict(frame=frame,facts=facts)]))
            s.want.append(["CardLockon",1,2,0,0])
            chain[0]["targets"] = [[1,2,0]]
        s.want.append(["ChainSet",0,4,1,90])
        refs = []
        if not target:
            s.want.extend([["CardHappen",16417,91,12<<16,91],["ChainSet",257,16,2,91]])
            chain.append(dict(number=2,player=1,zone=16,card=91,effect=12,state=0,now=[1,16,0],targets=[]))
            refs.append([3,9])
        k = len(s.want)
        s.want.append(["CardHappen",16389,91,11<<16,91])
        if target:
            s.want.append(["CardMove",1<<24|10<<16,27,16417,92])
        chain.append(dict(number=len(chain)+1,player=1,zone=2,card=91,effect=11,state=0,now=[1,2,0],targets=[]))
        s.want.append(["ChainSet",257,2,len(chain),91])
        ask = ["RunDialog",4,1,3]
        log_at = s.asked[-1]["end"]
        seen = [dict(player=x["player"],zone=x["zone"],card=x["card"],effect=x["effect"],turn=1) for x in chain]
        self.facts = dict(ask=ask,log_at=log_at,log=s.want[log_at:],chain=chain,pile_refs=refs,happened=seen,
                          resolving=None,activating=None,locked=[])
        self.end = dict(window="RunDialog",subtype=4,board=board)
        s.asked.append(dict(ask=ask,end=len(s.want),said=[dict(frame=self.end,facts=self.facts)]))
        s.e = Mock(side_effect=lambda op,p,z,*a:int(z!=16 or not target) if op=="DuelGetCardNum" else 1)
        s.pushed = {k} if target else {3,k}
        s.seat = Obj(stays={5:(9,1,16,91)},stay_count=9,pile_serial=8)
        s.arrivals = Obj(by_row={3:s.seat.stays[5]},entered={10:6},movement={10:9})
        s.pile = lambda p,z:[5] if z==16 and not target else []
        s.uid = lambda p,z,i:{(0,4):2,(1,2):7}.get((p,z),0)
        s.card = {2:90,5:91,7:91}.get
        return s

    def test_two_same_name_triggers_keep_distinct_sources_and_only_confirmed_permissions(self):
        s = self.group()
        self.assertEqual(targets.pending_sources(s),(5,7))
        self.assertEqual(s.next_used(5),(0,[7]))
        s.pushed = {5}
        self.assertEqual(s.next_used(0),(0,[7]))
        s.pushed.clear()
        self.assertEqual(targets.pending_sources(s),())
        s.pushed = {3}
        s.asked.pop()
        self.assertEqual(targets.pending_sources(s),())

    def test_our_target_prompt_and_their_public_hand_payment_are_in_the_same_group(self):
        s = self.group(target=True)
        self.assertEqual(s.next_used(0),(0,[7]))
        target = s.asked[1]["said"][0]
        for obj,k,v in ((target["facts"]["activating"],"card",91),
                        (target["frame"]["choices"][0],"args",[1,3,0,12]),
                        (self.end["board"]["cards"][2],"card_id",93),
                        (self.facts["chain"][0],"targets",[]),(s.asked[1],"end",3)):
            with patch.dict(obj,{k:v}):
                self.assertFalse(targets.pending_sources(s))
        for k in (1,2,3,4):
            s.want[-2][k] ^= 1
            self.assertFalse(targets.pending_sources(s))
            s.want[-2][k] ^= 1

    def test_no_unrelated_receipt_can_open_a_command(self):
        s = self.group()
        for obj,k,v in ((self.facts,"log_at",2),(self.facts,"log",s.want[2:]),(self.facts,"pile_refs",[[3,10]]),
                        (self.facts["chain"][-1],"effect",12),(self.facts["chain"][1],"state",1),
                        (self.facts["happened"][1],"zone",2),(self.end["board"]["cards"][1],"face_up",False),
                        (s.asked[-1],"ask",["RunDialog",4,1,1]),(s.asked[0],"end",2),
                        (s.seat.stays,5,(11,1,16,91))):
            with patch.dict(obj,{k:v}):
                self.assertFalse(targets.pending_sources(s))
        s.public.resolving = 1
        self.assertFalse(targets.pending_sources(s))

    def test_transfer_has_the_same_field_and_hand_before_the_cost(self):
        s = self.group(target=True)
        for j in (0,1):
            part = s.asked[j]["said"][0]
            board = part["frame"]["board"]
            for table,k,v in ((board["cards"][1],"face_up",False),(board["cards"][1],"card_id",93),
                              (board,"turn",2),(board,"phase",4),(part["facts"],"hand",[[0,90]])):
                with patch.dict(table,{k:v}):
                    self.assertFalse(targets.pending_sources(s))
            board["counts"][1][13] = 0
            self.assertFalse(targets.pending_sources(s))
            board["counts"][1][13] = 1
        self.facts["pile_names"] = [[1,16,0,92,93,9]]
        self.assertEqual(targets.pending_sources(s),(7,))
        self.facts["pile_names"][0][-1] = 8
        self.assertFalse(targets.pending_sources(s))

    def test_target_window_requires_an_actual_lock_in_the_following_log(self):
        s = self.group(target=True)
        frame = s.asked[1]["said"][0]["frame"]
        for k,v in (("window","RunDialog"),("subtype",8)):
            with patch.dict(frame,{k:v}):
                self.assertFalse(targets.pending_sources(s))
        del s.want[2]
        self.facts.update(log=s.want[2:])
        self.facts["chain"][0]["targets"] = []
        s.asked[-1]["end"] -= 1
        s.pushed = {3}
        self.assertFalse(targets.pending_sources(s))

    def test_open_questions_cannot_already_be_resolving_or_targeted(self):
        s = self.group(target=True)
        first,second = [x["said"][0]["facts"] for x in s.asked[:2]]
        with patch.dict(first,activating=second["activating"]):
            self.assertFalse(targets.pending_sources(s))
        for f in (first,second):
            for key,value in (("resolving",1),("locked",[[1,2,0]])):
                with patch.dict(f,{key:value}):
                    self.assertFalse(targets.pending_sources(s))

    def test_grave_source_must_still_be_the_numbered_visit(self):
        s = self.group()
        s.arrivals.movement[9] = 8
        for packet in s.asked:
            facts = packet["said"][0]["facts"]
            facts["pile_names"] = [[1,16,0,91,93,7]]
            self.assertFalse(targets.pending_sources(s))
            facts["pile_names"][0][-1] = 8
            self.assertEqual(targets.pending_sources(s),(5,7))

    def grave(self,s,names,final,banished=None):
        uids = [6+2*i for i in range(len(names))]
        for i,(u,m) in enumerate(zip(uids,names)):
            s.seat.stays[u] = (10+i,0,16,m)
        s.seat.stay_count += len(names)
        main,locate,name,engine = s.pile,s.uid,s.card,s.e.side_effect
        s.pile = lambda p,z:uids if (p,z)==(0,16) else main(p,z)
        s.uid = lambda p,z,i:uids[i] if (p,z)==(0,16) else locate(p,z,i)
        s.card = lambda u:names[uids.index(u)] if u in uids else name(u)
        s.e.side_effect = lambda op,p,z,*a: (len(names) if z==16 else 0) if p==0 and z in (16,17) else engine(op,p,z,*a)
        for q in s.asked:
            b = q["said"][0]["frame"]["board"]
            order = final if q is s.asked[-1] else names
            b["counts"][0][16] = len(order)
            b["cards"].extend(dict(player=0,locate=16,index=i,card_id=m,face_up=True) for i,m in enumerate(order))
        if banished:
            for q in s.asked:
                b = q["said"][0]["frame"]["board"]
                b["counts"][0][4] = 0
                b["cards"].pop(0)
            b["counts"][0][17] = 1
            b["cards"].append(dict(player=0,locate=17,index=0,card_id=banished,face_up=True))

    def grave_selection(self):
        s = self.group(target=True)
        self.grave(s,[94,95,94],[95,94,94])
        t = s.asked[1]
        f = t["said"][0]
        f["facts"].update(ask=["RunList",0,6,0],said=dict(text=94,mix=[]))
        t["ask"] = f["facts"]["ask"]
        options = [dict(api="list",args=[j],card_id=94,candidate_slot=[0,16,i]) for j,i in enumerate((0,2))]
        f["frame"].update(window="RunList",subtype=6,choices=options,
                          selection=dict(min=1,max=1,count=2,multi=False,picked=[]))
        s.want[2] = ["CardLockon",0,16 | 2<<8,0,0]
        self.facts.update(log=s.want[2:],pile_refs=[[2,10]])
        self.facts["chain"][0]["targets"] = [[0,16,2]]
        s.arrivals.by_row[2] = s.seat.stays[6]
        s.arrivals.entered[13] = 6
        s.arrivals.movement[13] = 9
        return s

    def test_my_numbered_grave_target_precedes_their_paid_trigger(self):
        s = self.grave_selection()
        f = s.asked[1]["said"][0]
        options = f["frame"]["choices"]
        self.assertEqual(targets.pending_sources(s),(7,))
        for obj,key,val in ((options[0],"candidate_slot",[0,16,2]),(f["frame"]["selection"],"max",2),
                            (self.facts,"pile_refs",[[2,12]]),(s.arrivals.by_row,2,s.seat.stays[10]),
                            (self.facts["chain"][0],"targets",[[0,16,0]])):
            with patch.dict(obj,{key:val}):
                self.assertFalse(targets.pending_sources(s))
        s.arrivals.by_row[2] = s.seat.stays[10]
        self.facts["pile_refs"] = [[2,12]]
        self.assertFalse(targets.pending_sources(s))  # the other copy would leave the pile unchanged

    def disabled(self,earlier):
        s = self.grave_selection()
        engine = s.e.side_effect
        s.e.side_effect = lambda op,p,z,*a:0 if op=="DuelGetCardNum" and (p,z)==(0,1) else engine(op,p,z,*a)
        n = 2+int(earlier)
        if earlier:
            first = deepcopy(s.asked[0])
            first["said"][0]["frame"]["choices"].insert(1,dict(api="list",args=[1],card_id=94,
                text_id=10<<16|94,candidate_slot=[0,16,2]))
            source = dict(player=0,zone=16,number=1,card=94,effect=11,state=0,now=[0,16,2],targets=[])
            s.want[1:1] = [["CardHappen",16544,94,11<<16,94],["ChainSet",0,16,1,94]]
            s.asked[0]["said"][0]["facts"].update(log_at=1,log=s.want[1:3],chain=[source],pile_refs=[[1,12]])
            s.asked[0]["end"] = 3
            s.asked[1]["end"] = 4
            s.asked[1]["said"][0]["facts"].update(log_at=3,chain=[source])
            s.asked.insert(0,first)
            s.want[5][3] += 1
            s.want[8][3] += 1
            s.pushed = {6}
            s.arrivals.by_row = {1:s.seat.stays[10],4:s.seat.stays[6]}
            s.arrivals.entered[13] = 8
            for link in self.facts["chain"]:
                link["number"] += 1
            self.facts["chain"].insert(0,dict(source,now=[0,16,1]))
            self.facts["happened"].insert(0,dict(turn=1,player=0,zone=16,card=94,effect=11))
            self.facts.update(pile_refs=[[4,10]],log_at=4)
        s.want.extend([["ChainRun",257,2,n,91],["CardDisable",0,0,n,91],["ChainEnd",257,2,n,91],
                       ["ChainRun",0,4,n-1,90],["ChainStep",0,4,0,90]])
        self.facts["chain"][-2]["state"] = 1
        self.facts["chain"][-1]["state"] = 2
        ask = ["WaitInput",7,21,-1]
        self.facts.update(ask=ask,log=s.want[self.facts["log_at"]:],resolving=n-1,
            field=[dict(at=[1,2],negated=True)],placing=dict(card=94,at=[0,16,2],seen=True))
        self.end.update(window="WaitInput",subtype=7,choices=[dict(api="target",args=[0,1,0,12])])
        s.asked[-1].update(end=len(s.want),ask=ask)
        return s

    def test_negated_response_can_end_without_a_separate_response_dialog(self):
        for earlier in (False,True):
            s = self.disabled(earlier)
            self.assertEqual(targets.pending_sources(s),(7,))
            for obj,key,val in ((self.facts,"resolving",0),(self.facts["placing"],"at",[0,16,0]),
                                (self.facts["field"][0],"negated",False),(self.facts["chain"][-1],"state",0),
                                (self.end["choices"][0],"args",[0,4,0,12])):
                with patch.dict(obj,{key:val}):
                    self.assertFalse(targets.pending_sources(s))
            for step in s.want[-5:]:
                step[4] ^= 1
                self.assertFalse(targets.pending_sources(s))
                step[4] ^= 1
            with patch.dict(self.end,choices=self.end["choices"]*2):
                self.assertFalse(targets.pending_sources(s))
            for invalid in (0,-1,65536):
                self.facts["ask"][2] = invalid
                self.assertFalse(targets.pending_sources(s))
            self.facts["ask"][2] = 21
            prior = s.asked[0]["said"][0]["frame"]["board"]
            prior["counts"][0][1] = 1
            self.assertFalse(targets.pending_sources(s))
            prior["counts"][0][1] = 0
            engine = s.e.side_effect
            with patch.object(s.e,"side_effect",lambda op,p,z,*a:1 if (p,z)==(0,1) else engine(op,p,z,*a)):
                self.assertFalse(targets.pending_sources(s))
        for obj,key,val in ((self.facts["chain"][0],"now",[0,16,2]),
                            (s.asked[1]["said"][0]["facts"],"pile_refs",[[1,10]]),
                            (s.arrivals.by_row,1,s.seat.stays[6])):
            with patch.dict(obj,{key:val}):
                self.assertFalse(targets.pending_sources(s))

    def self_banish(self):
        s = self.group()
        self.grave(s,[90,94],[94],banished=90)
        initial = s.asked[0]["said"][0]["frame"]
        initial["choices"][0]["candidate_slot"] = [0,16,0]
        s.want[1:3] = [["CardHappen",16480,90,11<<16,90],["CardMove",1<<24,16480,16418,90],
                       ["ChainSet",0,16,1,90]]
        self.facts.update(log=s.want[1:],pile_refs=[[1,10],[2,10],[4,9]])
        self.facts["happened"][0]["zone"] = 16
        self.facts["chain"][0].update(zone=16,now=[0,17,0])
        s.asked[-1]["end"] = len(s.want)
        s.pushed = {4,6}
        s.arrivals.by_row = {1:s.seat.stays[6],2:s.seat.stays[6],4:s.seat.stays[5]}
        s.arrivals.entered[12] = 3
        s.arrivals.movement[12] = 9
        return s

    def test_my_numbered_grave_source_can_leave_before_the_second_trigger(self):
        s = self.self_banish()
        initial = s.asked[0]["said"][0]["frame"]
        self.assertEqual(targets.pending_sources(s),(5,7))
        for obj,key,val in ((initial["choices"][0],"candidate_slot",[0,16,1]),
                            (s.arrivals.by_row,2,s.seat.stays[8]),(s.arrivals.entered,12,4),
                            (self.end["board"]["cards"][-1],"face_up",False),
                            (self.facts["chain"][0],"now",[0,16,1])):
            with patch.dict(obj,{key:val}):
                self.assertFalse(targets.pending_sources(s))

    def test_my_earlier_banishments_keep_visibility_name_and_arrival(self):
        for face,name in ((True,93),(False,93),(False,0)):
            s = self.self_banish()
            main,slot,card,engine = s.pile,s.uid,s.card,s.e.side_effect
            s.pile = lambda p,z:[12] if (p,z)==(0,17) else main(p,z)
            s.uid = lambda p,z,i:12 if (p,z,i)==(0,17,0) else slot(p,z,i)
            s.card = lambda u:93 if u==12 else card(u)
            s.e.side_effect = lambda op,p,z,*a: (int(face) if op=="DuelGetCardFace" else 1) if (
                p,z)==(0,17) else engine(op,p,z,*a)
            s.want[2][3] += 64
            self.facts["chain"][0]["now"][-1] += 1
            self.end["board"]["cards"][-1]["index"] = 1
            if face:
                s.seat.stays[12] = (8,0,17,93)
                s.seat.pile_entry = {12:7}
                s.arrivals.movement[8] = 7
            for q in s.asked:
                view = q["said"][0]
                b = view["frame"]["board"]
                b["counts"][0][17] += 1
                b["cards"].append(dict(player=0,locate=17,index=0,face_up=face,card_id=name))
                if face:
                    view["facts"]["pile_names"] = [[0,17,0,93,99,7]]
            self.assertEqual(targets.pending_sources(s),(5,7))
            for q in s.asked:
                view = q["said"][0]
                obj = view["frame"]["board"]["cards"][-1]
                for key,value in (("card_id",94),("face_up",not face)):
                    with patch.dict(obj,{key:value}):
                        self.assertFalse(targets.pending_sources(s))
                if face:
                    with patch.dict(view["facts"],pile_names=[[0,17,0,93,99,6]]):
                        self.assertFalse(targets.pending_sources(s))
                elif name:
                    with patch.dict(view["frame"]["board"],my_player=1):
                        size = view["frame"]["board"]["counts"][0][17]
                        self.assertIsNone(s.arrival_board(view,0,17,size,require_marks=False,closed={0}))

    def test_trigger_menu_after_a_resolved_spell_went_to_the_grave(self):
        s = self.group()
        packet = s.asked[0]["said"][0]
        s.want = [s.want[0],["CardMove",12<<16,16403,16417,91]]
        s.uids = [2,5]
        s.uid = lambda p,z,i:5 if (p,z,i)==(1,16,0) else 0
        s.e.side_effect = lambda op,p,z,*a:int(z==16)
        s.seat.pile_entry = {5:8}
        s.arrivals.entered[9] = 2
        s.arrivals.movement[9] = 8
        self.assertTrue(targets.trigger_boundary(s,packet,0,2))
        self.assertFalse(targets.trigger_boundary(s,packet,1,2))
        with patch.dict(packet["facts"],pile_names=[[1,16,0,91,93,7]]):
            self.assertFalse(targets.trigger_boundary(s,packet,0,2))
        for obj,key,bad in ((s.seat.pile_entry,5,9),(s.arrivals.entered,9,1),(s.arrivals.movement,9,7)):
            with patch.dict(obj,{key:bad}):
                self.assertFalse(targets.trigger_boundary(s,packet,0,2))
        for i in (1,2,3,4):
            s.want[1][i] ^= 64
            self.assertFalse(targets.trigger_boundary(s,packet,0,2))
            s.want[1][i] ^= 64
        s.uids[-1] = 7
        self.assertFalse(targets.trigger_boundary(s,packet,0,2))

    def test_my_grave_trigger_can_stay_and_be_promoted(self):
        s = self.group()
        self.grave(s,[90,94],[94,90])
        for q in s.asked:
            b = q["said"][0]["frame"]["board"]
            b["counts"][0][4] = 0
            b["cards"].pop(0)
        s.asked[0]["said"][0]["frame"]["choices"][0]["candidate_slot"] = [0,16,0]
        s.want[1:3] = [["CardHappen",16480,90,11<<16,90],["ChainSet",0,16,1,90]]
        self.facts.update(log=s.want[1:],pile_refs=[[1,10],[3,9]])
        self.facts["happened"][0]["zone"] = 16
        self.facts["chain"][0].update(zone=16,now=[0,16,1])
        s.arrivals.by_row[1] = s.seat.stays[6]
        self.assertEqual(targets.pending_sources(s),(5,7))
        self.facts["chain"][0]["now"] = [0,16,0]
        self.assertFalse(targets.pending_sources(s))

    def deck_pick(self):
        s = self.group()
        prior = s.asked[0]["said"][0]
        prior["frame"]["board"]["counts"][0][15] = 2
        ask = ["RunList",0,7,0]
        active = dict(player=0,zone=4,card=90,effect=11,now=[0,4,0])
        pick = deepcopy(prior)
        pick["facts"].update(ask=ask,log_at=1,log=s.want[1:2],activating=active,said=dict(text=289,mix=[]))
        pick["frame"].update(subtype=7,choices=[dict(api="pick",args=[0],card_id=95,own_deck_candidate=True)],
                             selection=dict(min=1,max=1,count=1,multi=True,picked=[]))
        confirm = deepcopy(pick)
        confirm["facts"].update(log_at=2,log=[])
        confirm["frame"]["selection"]["picked"] = [0]
        confirm["frame"]["choices"] = [dict(api="multi",args=[0],card_id=0)]
        s.asked.insert(1,dict(ask=ask,said=[pick,confirm],end=2))
        s.want[2:2] = [["CardMove",1<<24,30,16416,95],["DeckShuffle",0,0,0,0]]
        s.asked[-1]["end"] = len(s.want)
        self.facts.update(log_at=2,log=s.want[2:],pile_refs=[[5,9]])
        self.end["board"]["counts"][0][15:17] = [1,1]
        self.end["board"]["cards"].append(dict(player=0,locate=16,index=0,card_id=95,face_up=True))
        s.pushed = {5,7}
        s.arrivals.by_row = {5:s.seat.stays[5]}
        s.arrivals.entered[10] = 3
        name,engine = s.card,s.e.side_effect
        s.card = lambda u:95 if u==6 else 96 if u==8 else name(u)
        s.pile = lambda p,z:{(0,15):[6,8],(1,16):[5]}.get((p,z),[])
        s.e.side_effect = lambda op,p,z,*a:len(s.pile(p,z)) if op=="DuelGetCardNum" and z>=15 else engine(op,p,z,*a)
        return s,pick,confirm

    def test_single_deck_payment_requires_both_menu_states_and_a_public_arrival(self):
        s,pick,confirm = self.deck_pick()
        self.assertEqual(targets.pending_sources(s),(5,7))
        option,done = pick["frame"]["choices"][0],confirm["frame"]["choices"][0]
        with patch.dict(option,candidate_pile=[0,15]):
            self.assertEqual(targets.pending_sources(s),(5,7))
        for obj,k,bad in ((option,"candidate_pile",[1,17]),(option,"origin",[1,17,0]),(option,"text_id",1),
                          (done,"card_id",96),(done,"origin",[1,17,0]),(done,"candidate_slot",[1,17,0]),
                          (done,"candidate_pile",[0,15]),(done,"own_deck_candidate",True),(done,"args",[False])):
            with patch.dict(obj,{k:bad}):
                self.assertFalse(targets.pending_sources(s))
        for obj,key,bad in ((pick["frame"]["choices"][0],"own_deck_candidate",False),
                            (pick["frame"]["choices"][0],"card_id",96),(confirm["facts"],"log_at",1),
                            (confirm["frame"]["selection"],"picked",[]),(s.arrivals.entered,10,4),
                            (self.end["board"]["cards"][-1],"card_id",96),
                            (s.asked[1],"said",[pick]),(confirm["frame"]["board"],"my_player",1)):
            with patch.dict(obj,{key:bad}):
                self.assertFalse(targets.pending_sources(s))
        for row,i in ((2,1),(2,2),(2,3),(2,4),(3,1)):
            s.want[row][i] ^= 1
            self.assertFalse(targets.pending_sources(s))
            s.want[row][i] ^= 1
        self.end["board"]["counts"][0][15] = 2
        self.assertFalse(targets.pending_sources(s))

    def test_hand_cost_is_banished_without_naming_an_older_back(self):
        s = self.group(target=True)
        engine,card = s.e.side_effect,s.card
        s.e.side_effect = lambda op,p,z,*a:(int(op=="DuelGetCardNum") if z==17 else engine(op,p,z,*a))
        s.pile = lambda p,z:[13] if (p,z)==(1,17) else []
        def public(uid):
            self.assertNotEqual(uid,13)
            return card(uid)
        s.card = public
        s.want[5] = ["CardMove",1<<24,27,16483,92]
        self.facts["log"] = s.want[2:]
        self.end["board"]["counts"][1][16] = 0
        self.end["board"]["cards"][2].update(locate=17,index=1)
        for step in s.asked:
            b = step["said"][0]["frame"]["board"]
            b["counts"][1][17] = 2 if b is self.end["board"] else 1
            b["cards"].append(dict(player=1,locate=17,index=0,face_up=False,card_id=0))
        self.assertEqual(targets.pending_sources(s),(7,))
        for step in s.asked:
            old = step["said"][0]["frame"]["board"]["cards"][-1]
            for key,bad in (("face_up",True),("card_id",93)):
                with patch.dict(old,{key:bad}):
                    self.assertFalse(targets.pending_sources(s))
        s.arrivals.entered[10] += 1
        self.assertFalse(targets.pending_sources(s))
        s.arrivals.entered[10] -= 1
        s.card = lambda uid:93 if uid==13 else card(uid)
        s.e.side_effect = lambda op,p,z,*a:1 if z==17 else engine(op,p,z,*a)
        s.seat.stays[13] = (8,1,17,93)
        s.seat.pile_entry = {13:6}
        s.arrivals.movement[8] = 6
        for step in s.asked:
            view = step["said"][0]
            view["frame"]["board"]["cards"][-1].update(face_up=True,card_id=93)
            view["facts"]["pile_names"] = [[1,17,0,93,94,6]]
        self.assertEqual(targets.pending_sources(s),(7,))
        with patch.dict(s.seat.pile_entry,{13:7}):
            self.assertFalse(targets.pending_sources(s))
        with patch.dict(self.facts,pile_names=[[1,17,0,93,94,7]]):
            self.assertFalse(targets.pending_sources(s))
