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
