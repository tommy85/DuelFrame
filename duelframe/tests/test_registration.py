"""Registration is limited to a previously executed, public chain prefix."""
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock

from duelframe.shadow import registration
from duelframe.shadow.shadow import Shadow


class Registration(TestCase):
    def scene(self,declined=False):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 0,1,4,2
        s.registrations,s.pushed = {},set()
        s.want = [["ChainEnd",0,7,1,77],["CardHappen",16386,90,11<<16,90],["RunDialog",0,4,90,0],
                  ["ChainSet",0,1,1,90],["CardHappen",16389,91,12<<16,91],["ChainSet",257,2,2,91]]
        s.uids = [6,2,0,2,0,0]
        s.e = Mock(return_value=1)
        s.waiting = s.e.waiting = ("WaitInput",5,0,2,1) if declined else None
        self.slots = {(0,1,0):2,(1,2,0):5}
        s.uid = lambda p,z,i:self.slots.get((p,z,i))
        s.card = {2:90,5:91,7:91}.get
        counts = [[0]*18 for _ in (0,1)]
        counts[0][1] = counts[1][2] = 1
        board = dict(my_player=0,turn=2,phase=2,turn_player=0,counts=counts,cards=[
            dict(player=p,locate=z,index=i,card_id=s.card(u),face_up=True)
            for (p,z,i),u in self.slots.items()])
        links = [dict(player=p,zone=z,number=k,card=m,effect=10+k,state=0,targets=[],now=[p,z,0])
                 for k,(p,z,m) in enumerate(((0,1,90),(1,2,91)),1)]
        happened = [dict(turn=2,player=p,zone=z,effect=11+p,card=m) for p,z,m in ((0,1,90),(1,2,91))]
        self.menu = [dict(api="list",args=[0],card_id=90,text_id=10<<16|90,candidate_slot=[0,1,0]),
                     dict(api="pass",args=[])]
        def packet(ask,base,end,opts,subtype):
            f = dict(ask=ask,log_at=base,log=deepcopy(s.want[base:end]),locked=[],resolving=None,activating=None,
                     said=dict(text=403,mix=[]),chain=links if end==6 else [],happened=happened if end==6 else [])
            r = dict(window=ask[0],subtype=subtype,choices=opts,board=deepcopy(board))
            return dict(ask=ask,end=end,said=[dict(frame=r,facts=f)])
        s.asked = [packet(["RunList",0,39,0],0,1,self.menu,39),
                   packet(["RunDialog",6,1,90],1,1,[dict(api="dialog",args=[0],text_id=90)],6),
                   packet(["RunDialog",4,1,3],1,6,[dict(api="dialog",args=[0])],4)]
        self.final = s.asked[-1]["said"][0]
        s.stack = []
        for i,calls in enumerate(([("DuelDlgSetResult",1),("DuelListSetCardExData",0,1),("DuelListSetIndex",0)],
                                  [("DuelDlgSetResult",0)])):
            s.stack.append(Obj(cursor=1,next=i+1,why="mine",waiting=(*s.asked[i]["ask"],0),
                               ways=[calls],n=1,applied={tuple(calls)}))
        self.first = dict(links[0],uid=2,state=0 if declined else 1)
        s.public = Obj(chain=[self.first],locked=[],activating=None,resolving=None if declined else 1)
        self.off = Obj(want=s.want[4],got=None if declined else ["ChainRun",0,1,1,90],
                       raw=None if declined else ("ChainRun",0,1,2<<16|1))
        return s

    def rewind(self,s):
        s.cursor,s.next = 1,0
        s.public.chain.clear()
        s.public.resolving = None

    def test_both_native_failure_paths_still_require_an_explicit_permission(self):
        for declined in (True,False):
            s = self.scene(declined)
            registration.remember(s,self.off)
            self.assertIn(4,s.registrations)
            self.rewind(s)
            self.assertFalse(registration.replay(s))
            s.pushed.add(4)
            self.assertEqual(registration.replay(s),(5,))
            self.slots[1,2,0] = 7
            self.assertFalse(registration.replay(s))  # same name, different instance

    def test_no_registration_from_an_unmatched_question_or_link(self):
        for issue in ("missing","receipt","targets","uid","different","window","pending","effect","same seat","prompt",
                      "raw","callback","stale","unapplied","gone","not chosen"):
            s = self.scene()
            if issue=="missing": s.stack.pop()
            if issue=="receipt": self.final["facts"]["log_at"] = 2
            if issue=="targets": self.first["targets"] = [dict(slot=(1,2,0),uid=5)]
            if issue=="uid": s.uids[1] = 4
            if issue=="different": self.off.got[4] = 92
            if issue=="window": s.asked.pop()
            if issue=="pending": s.stack[1].n = 0
            if issue=="effect": self.final["facts"]["chain"][1]["effect"] += 1
            if issue=="same seat": self.final["frame"]["board"]["my_player"] = 1
            if issue=="prompt": self.menu[0]["card_id"] = 91
            if issue=="raw": self.off.raw = ("ChainRun",0,1,4<<16|1)
            if issue=="callback": s.stack[0].waiting = ("RunDialog",3,1,0,0)
            if issue=="stale":
                s.stack[0].ways = s.stack[1].ways
                s.stack[0].applied = s.stack[1].applied
            if issue=="unapplied": s.stack[0].applied = None
            if issue=="gone": self.final["facts"]["chain"][1]["now"] = None
            if issue=="not chosen": s.stack[0].applied = {(("DuelListSetIndex",1),)}
            registration.remember(s,self.off)
            self.assertFalse(s.registrations,issue)

    def test_replay_rejects_a_changed_batch_or_another_menu(self):
        s = self.scene()
        registration.remember(s,self.off)
        self.rewind(s)
        s.pushed.add(4)
        self.final["facts"]["chain"][1]["now"] = None
        self.assertFalse(registration.replay(s))
        self.final["facts"]["chain"][1]["now"] = [1,2,0]
        s.next += 1
        self.assertFalse(registration.replay(s))
        s.next -= 1
        s.want[2][3] = self.final["facts"]["log"][1][3] = 91
        self.assertFalse(registration.replay(s))
