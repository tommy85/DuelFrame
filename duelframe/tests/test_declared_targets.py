"""Bind a submitted lock to an instance before consulting hidden classes."""
from collections import Counter
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from duelframe.shadow import engine as d, targets
from duelframe.shadow.shadow import Shadow


class PublicResolution(unittest.TestCase):
    def scene(self, p=0, grave=True):
        s = Shadow.__new__(Shadow)
        s.him,s.me,s.next,s.cursor = p,1-p,0,0
        self.slot = (1-p,2,0)
        self.cards = {2+p:71,4+p:71,9-p:87}
        s.card = self.cards.get
        s.pile = lambda side,z:[2+p,4+p] if (side,z)==(p,16) else []
        s.uid = lambda side,z,i: (s.pile(side,z)[i] if (side,z)==(p,16)
                                  else 9-p if (side,z,i)==self.slot else 0)
        s.e = Mock(side_effect=lambda fn,*args:2 if fn=="DuelGetCardNum" else 1)
        s.seat = Obj(stays={2+p:(1,p,16,71),4+p:(2,p,16,71)})
        s.arrivals = Obj(by_row={0:s.seat.stays[4+p]})
        s.public = Obj(chain=[],locked=[],activating=None,resolving=None)
        self.item = [71,4+p,16,71 | 11<<16,136,0]
        if grave:
            s.waiting = s.e.waiting = ("RunList",p,39,0,p)
            s.public.said = dict(text=403,mix=[])
            s.want = [["CardHappen",16480+p,71,12<<16,71],["CardLockon",1-p,2,0,0],
                      ["ChainSet",257*p,16,1,71]]
            chain = [dict(player=p,zone=16,number=1,card=71,effect=12,state=0,
                          now=[p,16,1],targets=[list(self.slot)])]
        else:
            s.waiting = s.e.waiting = ("WaitInput",9,71,-1,p)
            s.public.said = dict(text=1,mix=[[1,113],[8,1]])
            s.public.chain = [dict(player=p,zone=13,number=1,card=71,effect=11,state=1)]
            s.public.resolving = 1
            s.want = [["CardLockon",1-p,2,1,0],["CardMove",6<<16,16388+1-p,16544+1-p,87],
                      ["ChainEnd",257*p,13,1,71]]
            chain = []
        ask = ["RunDialog",4,1,3]
        self.f = dict(log_at=0,log=s.want,ask=ask,chain=chain,pile_refs=[[0,2]] if grave else [])
        self.b = dict(my_player=1-p)
        s.asked = [dict(end=3,ask=ask,said=[dict(frame=dict(board=self.b),facts=self.f)])]
        return s

    def test_only_a_verified_trigger_removes_the_pass_from_the_real_menu(self):
        s = self.scene()
        s.whose,s.stats,s.stack = lambda n:0,Counter(),[]
        s.e.list.return_value = dict(multi=False,min=1,max=1,items=[self.item])
        s.items = lambda:[self.item]
        choose = d.submit(s.e,"RunList",39,dict(api="list",args=[0]))
        decline = d.submit(s.e,"RunList",39,dict(api="pass",args=[]))
        self.assertEqual(s.ways(),[choose])
        self.f["chain"][0]["now"] = [0,16,0]
        self.assertEqual(s.ways(),[choose,decline])

    def test_trigger_needs_this_arrival_and_link_not_another_copy(self):
        for p in (0,1):
            s = self.scene(p)
            self.assertTrue(targets.grave_activation(s,self.item))
            self.assertFalse(targets.grave_activation(s,[71,p+2,*self.item[2:]]))
            self.assertFalse(targets.grave_activation(s,[*self.item[:3],71 | 12<<16,136,0]))
            s.want.extend([["ChainRun",*s.want[2][1:]],["ChainEnd",*s.want[2][1:]]])
            self.f["chain"] = []
            s.asked[0]["end"] += 2
            self.assertTrue(targets.grave_activation(s,self.item))
            s.want[-1][-1] += 1
            self.assertFalse(targets.grave_activation(s,self.item))

    def test_resolved_phase_trigger_uses_the_arrival_before_promotion(self):
        for p in (0,1):
            s = self.scene(p)
            s.waiting = s.e.waiting = ("WaitInput",4,0,2,p)
            s.want[1:] = [[view,257*p,16,1,71] for view in ("ChainSet","ChainRun","ChainEnd")]
            s.asked[0]["end"] = len(s.want)
            self.f["chain"] = []
            self.b.update(counts=[[0]*18 for _ in range(2)],
                          cards=[dict(player=p,locate=16,index=1,face_up=True,card_id=71)])
            self.b["counts"][p][16] = 2
            self.item[4] |= 1<<16
            other = [71,p+2,*self.item[2:]]
            menu = [other,self.item]
            s.items = lambda:menu
            self.assertEqual(targets.phase_grave(s),1)
            menu.reverse()
            self.assertEqual(targets.phase_grave(s),0)
            for row in (["CardMove",0,16480+p,26+p,71],["CardLockon",p,272,1,0],
                        ["CardHappen",16480+p,71,12<<16,71]):
                s.want.insert(-1,row)
                s.asked[0]["end"] += 1
                self.assertIsNone(targets.phase_grave(s))
                s.want.pop(-2)
                s.asked[0]["end"] -= 1
            self.b["counts"][p][16] = 3
            self.assertIsNone(targets.phase_grave(s))
            self.b["counts"][p][16] = 2
            self.b.update(turn_player=p,phase=0)
            s.want.extend([["TurnChange",p,0,0,0],["PhaseChange",p,0,0,0],
                           ["CardHappen",36+p,81,0,0],["CardMove",9<<16,30+p,90+p,0]])
            s.asked[0]["end"] += 4
            self.assertEqual(targets.phase_grave(s),0)
            for row,col,value in ((-2,4,81),(-2,1,100+p),(-3,2,2),(-1,1,0),(-4,1,1-p)):
                old,s.want[row][col] = s.want[row][col],value
                self.assertIsNone(targets.phase_grave(s))
                s.want[row][col] = old
            del s.want[-4:]
            s.asked[0]["end"] -= 4
            s.battle_steps = {0:(3,1)}
            self.assertIsNone(targets.phase_grave(s))
            s.battle_steps.clear()
            menu.append(self.item[:])
            self.assertIsNone(targets.phase_grave(s))
            menu.pop()
            for obj,k,bad in ((self.f,"pile_refs",[]),(self.f,"log_at",1),
                              (s.want[-1],4,72),(self.item,3,71 | 12<<16),
                              (self.item,4,2<<16),(self.item,5,3),(self.item,1,p+2)):
                old,obj[k] = obj[k],bad
                self.assertIsNone(targets.phase_grave(s),k)
                obj[k] = old
            s.seat.stays[p+2] = s.seat.stays[p+4]
            self.assertIsNone(targets.phase_grave(s))

    def test_a_set_card_from_the_grave_remains_hidden_after_the_phase(self):
        for p in (0,1):
            s = self.scene(p)
            s.waiting = s.e.waiting = ("WaitInput",4,0,2,p)
            self.item[4] |= 1<<16
            s.items = lambda:[[71,2+p,*self.item[2:]],self.item]
            def read(fn,*args):
                if fn=="DuelGetCardNum":
                    return 2 if args[1]==16 else 0
                return {"DuelGetCurrentPhase":5,"DuelWhichTurnNow":p,"DuelGetTurnNum":3}[fn]
            s.e.side_effect = read
            s.want[1:] = [["ChainSet",257*p,16,1,71],["ChainRun",257*p,16,1,71],
                          ["ChainStep",257*p,16,0,71],["CardMove",11<<16,16480+p,16+p,71],
                          ["CardSet",p,8,0,0],["ChainEnd",257*p,16,1,71],
                          ["TurnChange",1-p,0,0,0],["PhaseChange",1-p,0,0,0]]
            self.f.update(chain=[],pile_refs=[[0,2],[4,2]],ask=["WaitInput",1,0,-1])
            self.b.update(turn_player=1-p,phase=0,turn=4,counts=[[0]*18 for _ in range(2)],
                          cards=[dict(player=p,locate=16,index=0,face_up=True,card_id=71),
                                 dict(player=p,locate=8,index=0,face_up=False,card_id=0)])
            self.b["counts"][p][16] = self.b["counts"][p][8] = 1
            s.asked[0].update(end=len(s.want),ask=self.f["ask"])
            s.arrivals.by_row[4] = s.arrivals.by_row[0]
            self.assertEqual(targets.phase_grave(s),1)
            suffix = s.want[-2:]
            del s.want[-2:]
            s.asked[0]["end"] -= 2
            self.assertIsNone(targets.phase_grave(s))
            with patch.dict(self.b,turn_player=p,phase=5,turn=3):
                self.assertIsNone(targets.phase_grave(s))
                with patch.dict(self.f,ask=["RunDialog",4,1,0]),patch.dict(s.asked[0],ask=["RunDialog",4,1,0]):
                    self.assertEqual(targets.phase_grave(s),1)
            s.want.extend(suffix)
            s.asked[0]["end"] += 2
            for row,col,bad in ((4,3,18+p),(4,4,72),(5,2,9),(7,1,p),(8,2,1)):
                old,s.want[row][col] = s.want[row][col],bad
                self.assertIsNone(targets.phase_grave(s))
                s.want[row][col] = old
            for bad in (dict(card_id=71),dict(face_up=True),dict(locate=9)):
                with patch.dict(self.b["cards"][1],bad):
                    self.assertIsNone(targets.phase_grave(s))
            s.arrivals.by_row[4] = s.seat.stays[2+p]
            self.assertIsNone(targets.phase_grave(s))

    def test_end_phase_revival_uses_the_two_receipts_for_one_stay(self):
        for p in (0,1):
            s = self.scene(p)
            s.waiting = s.e.waiting = ("WaitInput",4,0,2,p)
            self.item[4] |= 1<<16
            s.items = lambda:[[71,2+p,*self.item[2:]],self.item]
            s.e.side_effect = lambda name,*a: (5 if name=="DuelGetCurrentPhase"
                else 2 if name=="DuelGetCardNum" and a[1]==16 else 0)
            spot = 16390+p
            s.want[1:] = [["ChainSet",257*p,16,1,71],["ChainRun",257*p,16,1,71],
                          ["ChainStep",257*p,16,0,71],["CardMove",3<<16,16480+p,spot,71],
                          ["RunSpSummon",spot,0,0,71],["CutinSuccess",p,0,4,71],
                          ["ChainEnd",257*p,16,1,71]]
            self.f.update(chain=[],pile_refs=[[0,2],[4,2]])
            self.b.update(cards=[dict(player=p,locate=z,index=0,face_up=True,card_id=71)
                                 for z in (16,3)],counts=[[0]*18 for _ in range(2)])
            self.b["counts"][p][16] = self.b["counts"][p][3] = 1
            s.asked[0]["end"] = len(s.want)
            s.arrivals.by_row[4] = s.arrivals.by_row[0]
            self.assertEqual(targets.phase_grave(s),1)
            for row,col,bad in ((3,1,257*(1-p)),(4,1,0),(4,2,16416+p),(5,1,spot+2),
                                (6,3,0),(6,4,72),(7,2,3)):
                old,s.want[row][col] = s.want[row][col],bad
                self.assertIsNone(targets.phase_grave(s))
                s.want[row][col] = old
            with patch.dict(self.b["cards"][1],card_id=72):
                self.assertIsNone(targets.phase_grave(s))
            self.b["counts"][p][16] = 2
            self.assertIsNone(targets.phase_grave(s))
            self.b["counts"][p][3] = 0
            self.b["cards"][1].update(locate=16,index=1)
            s.want.extend([["CardHappen",16392+p,90,11<<16,90],["ChainSet",257*p,4,1,90],
                           ["ChainRun",257*p,4,1,90],["ChainStep",257*p,4,0,90],
                           ["CardMove",8<<16,spot,16480+p,71],["ChainEnd",257*p,4,1,90]])
            s.asked[0]["end"] = len(s.want)
            self.assertEqual(targets.phase_grave(s),1)
            s.seat.pile_entry = {2+p:14}
            s.arrivals.movement = {1:14}
            with patch.dict(self.f,pile_names=[[p,16,0,71,84,14]]):
                self.assertEqual(targets.phase_grave(s),1)
                self.f["pile_names"][0][5] = 13
                self.assertIsNone(targets.phase_grave(s))
            with patch.dict(self.b["cards"][1],card_id=72):
                self.assertIsNone(targets.phase_grave(s))
            self.f["pile_refs"][1][1] = 1
            self.assertIsNone(targets.phase_grave(s))
            self.f["pile_refs"][1][1] = 2
            s.arrivals.by_row[4] = s.seat.stays[2+p]
            self.assertIsNone(targets.phase_grave(s))

    def test_unrelated_or_partial_trigger_retains_pass(self):
        s = self.scene()
        for obj,k,bad in ((self.f,"pile_refs",[]),(self.b,"my_player",0),(s.want[0],3,0),
                          (s.want[1],3,1),(s.want[2],3,2),(self.f["chain"][0],"targets",[]),
                          (self.f["chain"][0],"now",[0,16,0]),(self.f["chain"][0],"now",[0,16,90]),
                          (s.asked[0],"end",2),(self.f,"log_at",1),(s.public.said,"text",402)):
            old,obj[k] = obj[k],bad
            self.assertFalse(targets.grave_activation(s,self.item),k)
            obj[k] = old

    def test_resolution_needs_same_highlight_exit_and_source(self):
        for p in (0,1):
            s = self.scene(p,grave=False)
            offered = {self.slot:self.slot,(p,2,0):(p,2,0)}
            self.assertEqual(targets.highlighted_exit(s,offered),self.slot)
            for obj,k,bad in ((self.f,"log_at",1),(self.b,"my_player",p),(s.want[0],2,3),
                              (s.want[0],3,0),(s.want[1],2,16390+1-p),(s.want[1],4,0),
                              (s.want[1],1,0),(s.want[1],3,16416+1-p),(s.want[1],3,16544+p),
                              (s.want[1],3,16416+1-p+(90<<6)),(s.want[2],3,2),(s.public.chain[0],"state",2),
                              (s.public.said,"mix",[[1,113],[8,2]]),(s.asked[0],"end",2)):
                old,obj[k] = obj[k],bad
                self.assertIsNone(targets.highlighted_exit(s,offered),k)
                obj[k] = old
            self.assertIsNone(targets.highlighted_exit(s,{}))
            self.cards[8+p] = 87
            with patch.object(s,"uid",return_value=8+p):
                self.assertIsNone(targets.highlighted_exit(s,offered))
            self.cards[9-p] += 1
            self.assertIsNone(targets.highlighted_exit(s,offered))


class OptionalActivation(unittest.TestCase):
    def scene(self, p=0, flip=False, grave=False):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1-p,p,2,0
        s.stats,s.whose = Counter(),lambda n:0
        zone, effect = (9,11) if grave else (12,0)
        uid = 100+p
        s.waiting = ("RunDialog",3,1,uid,p)
        self.mix = [[1,226],[5,709]]
        s.e = Mock(waiting=s.waiting)
        s.e.side_effect = lambda fn,owner,z,*args: 3 if z==16 else 1
        s.e.dialog.return_value = dict(mix=self.mix)
        s.uid = lambda side,z,i:uid if (side,z,i)==(p,zone,0) else 0
        s.card = {uid:709}.get
        active = dict(player=p,zone=zone,card=709,uid=uid,effect=effect)
        s.public = Obj(chain=[],locked=[],activating=active,resolving=None)
        loc = 16384 | zone<<1 | p
        first = ["CardFlipTurn",loc,1,0,709] if flip else ["CardMove",4<<16,26+p,loc,709]
        side,z,i = target = [p,16,2] if grave else [1-p,4,0]
        s.want = [first,["CardHappen",loc,709,effect<<16,709],
                  ["CardLockon",side,z | i<<8,0,0],["ChainSet",257*p,zone,1,709]]
        s.uids = [0 if flip else uid,uid]
        self.link = dict(player=p,zone=zone,number=1,card=709,effect=effect,
                         state=0,now=[p,zone,0],targets=[target])
        ask = ["RunDialog",4,1,1]
        self.f = dict(log_at=0,log=s.want,ask=ask,chain=[self.link])
        s.asked = [dict(end=4,ask=ask,said=[dict(frame=dict(board=dict(my_player=s.me)),facts=self.f)])]
        return s

    def test_the_declaration_only_confirms_use_and_does_not_choose_a_target(self):
        for p in (0,1):
            for flip in (False,True):
                for grave in (False,True):
                    s = self.scene(p,flip,grave)
                    self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
                    self.assertEqual(s.cursor,2)
                    self.assertFalse(s.public.locked)
                    s.want.extend([["ChainRun",*s.want[3][1:]],["ChainEnd",*s.want[3][1:]]])
                    s.asked[0]["end"] += 2
                    self.f["chain"] = []
                    self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])

    def test_conflicting_source_receipt_or_incomplete_interval_cannot_confirm(self):
        s = self.scene()
        for obj,k,bad in ((s.want[0],2,28),(s.want[1],3,1),(s.uids,0,102),(s.uids,1,102),
                          (s.want[2],3,1),(s.want[2],2,16 | 3<<8),(s.want[3],3,2),
                          (s.want[3],4,710),(self.mix[1],1,710),(self.mix[0],1,270),
                          (s.public.activating,"uid",102),(self.link,"targets",[]),
                          (self.link,"effect",11),(self.f,"log_at",1),(s.asked[0],"end",3)):
            with self.subTest(field=k,value=bad):
                old,obj[k] = obj[k],bad
                self.assertFalse(targets.optional_activation(s,100,self.mix))
                obj[k] = old
        s.uid = lambda *_:102
        self.assertFalse(targets.optional_activation(s,100,self.mix))

    def test_another_window_or_link_keeps_the_negative_answer_available(self):
        s = self.scene()
        decline = [("DuelDlgSetResult",0)]
        for key,value in (("resolving",1),("chain",[self.link]),("locked",[[1,2,0]])):
            with self.subTest(key=key), patch.object(s.public,key,value):
                self.assertIn(decline,s.ways())
        s.asked.insert(0,dict(end=1))
        s.next = 1
        self.assertIn(decline,s.ways())


class DeclaredTargets(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.me,s.him,s.cursor,s.next = 1,0,1,0
        self.pile = [2,4,6]
        self.names = {2:41,4:41,6:43,8:50,10:60,12:70,14:71}
        self.cells = {(0,4,0):8,(0,3,0):10,(0,8,0):12}
        s.pile = lambda p,z:self.pile if (p,z)==(0,16) else [14] if (p,z)==(0,14) else []
        s.uid = lambda p,z,i:self.pile[i] if (p,z)==(0,16) else self.cells.get((p,z,i),0)
        s.card,s.first = self.names.get,lambda m:41 if m==42 else m
        s.seat = Obj(stays={u:(u+10,0,16,self.names[u]) for u in self.pile})
        s.arrivals = Obj(by_row={1:s.seat.stays[4]})
        active = dict(player=0,zone=4,uid=8,card=50,effect=12)
        s.public = Obj(chain=[],locked=[],resolving=None,activating=active,said=dict(text=94,mix=[]))
        s.e = Mock()
        s.e.side_effect = lambda fn,p,z,*a: (d.TARGET if fn=="DuelComGetCommandMask"
            else len(self.pile) if fn=="DuelGetCardNum" and z==16 else 1)
        s.e.basic.side_effect = lambda p,z,i:[0]*9+[3,4]
        s.waiting = s.e.waiting = ("RunList",0,6,0,0)
        s.e.list.return_value = dict(min=1,max=1,multi=False)
        self.cards = [[41,2,16],[42,4,16]]
        s.items = lambda:[[*x,0,8,0] for x in self.cards]
        s.whose,s.say,s.stack,s.stats = lambda n:0,None,[],Counter()
        s.pairs,s.ordered_locks = {},set()
        s.want = [["CardHappen",16392,50,12<<16,50],["CardLockon",0,528,0,0],["ChainSet",0,4,1,50]]
        s.uids = [8]
        link = dict(number=1,player=0,zone=4,card=50,effect=12,state=0,now=[0,4,0],targets=[[0,16,2]])
        ask = ["RunDialog",4,1,3]
        self.f = dict(log_at=0,log=s.want,ask=ask,chain=[link],pile_refs=[[1,14]])
        self.board = dict(my_player=1)
        s.asked = [dict(end=3,ask=ask,said=[dict(frame=dict(board=self.board),facts=self.f)])]

    def test_one_answer_even_when_no_product_class_matches(self):
        s = self.s
        with patch.object(targets,"products",side_effect=AssertionError):
            self.assertEqual(s.ways(),[d.submit(s.e,"RunList",6,dict(api="list",args=[1]))])
            self.cards.reverse()
            self.assertEqual(targets.selection(s,self.cards),[0])
        self.assertEqual(s.stats["list bound to declared target"],1)

    def test_no_other_copy_or_duplicate_uid_can_substitute(self):
        s = self.s
        for items in ([[41,2,16]],[[41,4,3]],[[43,4,16]],[[41,4,16],[42,4,16]]):
            self.cards[:] = items
            self.assertEqual(s.ways(),[])

    def test_pile_header_is_only_an_intermediate_step(self):
        s = self.s
        s.waiting = s.e.waiting = ("WaitInput",8,50,0,0)
        s.e.slots.return_value = [(0,16,0),(0,16,1)]
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,16,0,12)]])
        s.e.slots.return_value = [(0,16,1)]
        self.assertEqual(s.ways(),[])
        s.e.slots.return_value = [(0,16,1),(0,16,2)]
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,16,2,12)]])

    def test_wrong_link_interval_or_arrival_is_no_evidence(self):
        s = self.s
        for obj,k,v in ((s.asked[0],"end",2),(self.f,"log",s.want[1:]),(self.f,"log_at",1),
                        (self.f,"pile_refs",[[1,12]]),(self.board,"my_player",0),
                        (self.f["chain"][0],"targets",[[0,16,1]]),(self.f["chain"][0],"effect",13),
                        (s.public.activating,"uid",10),(s.arrivals.by_row,1,s.seat.stays[2])):
            with patch.dict(obj,{k:v}):
                self.assertIsNone(targets.observed(s),k)
        s.public.resolving = 1
        self.assertIsNone(targets.observed(s))
        s.public.resolving = None
        s.uids[0] = 10
        self.assertIsNone(targets.observed(s))

    def test_an_idle_or_higher_link_cannot_hide_a_contradiction(self):
        s = self.s
        s.want.append(["Idle",0,0,0,0])
        s.asked[0]["end"] += 1
        self.assertEqual(targets.selection(s,self.cards),[1])
        for event in ("PhaseChange","TurnChange"):
            s.want[-1][0] = event
            self.assertIsNone(targets.observed(s))
        s.want[-1][0] = "Idle"
        self.f["chain"][0]["effect"] = 13
        self.assertIsNone(targets.observed(s))
        s.want.append(["ChainSet",257,3,2,51])
        s.asked[0]["end"] += 1
        self.f["chain"].append(dict(number=2,player=1,zone=3,card=51,effect=11,state=0))
        self.assertIsNone(targets.observed(s))
        self.f["chain"][0]["effect"] = 12
        self.assertEqual(targets.selection(s,self.cards),[1])
        s.want.extend([["ChainRun",257,3,2,51],["ChainEnd",257,3,2,51]])
        s.asked[0]["end"] += 2
        self.f["chain"][1]["state"] = 2
        self.assertEqual(targets.selection(s,self.cards),[1])
        for k,view in ((-2,"ChainEnd"),(-1,"ChainRun")):
            prev,s.want[k][0] = s.want[k][0],view
            self.assertIsNone(targets.observed(s))
            s.want[k][0] = prev
        self.f["chain"][1]["state"] = 1
        self.assertIsNone(targets.observed(s))

    def test_owning_link_stays_visible_after_resolving_above_another(self):
        s = self.s
        lower = dict(player=1,zone=3,card=51,state=0,number=1)
        s.public.chain.append(lower.copy())
        self.f["chain"][0].update(state=2,number=2)
        self.f["chain"].insert(0,lower)
        s.want[-1][3] = 2
        s.want.extend([["ChainRun",0,4,2,50],["ChainEnd",0,4,2,50]])
        s.asked[0]["end"] += 2
        self.assertEqual(targets.selection(s,self.cards),[1])
        self.f["chain"].pop()
        self.assertIsNone(targets.observed(s))
        s.want.extend([["ChainRun",257,3,1,51],["ChainEnd",257,3,1,51]])
        s.asked[0]["end"] += 2
        self.f["chain"].clear()
        self.assertEqual(targets.selection(s,self.cards),[1])

    def test_closed_link_needs_its_own_run_and_end(self):
        s = self.s
        s.want.extend([["ChainRun",0,4,1,50],["ChainEnd",0,4,1,50]])
        s.asked[0]["end"] += 2
        self.assertIsNone(targets.observed(s))
        self.f["chain"].clear()
        self.assertEqual(targets.selection(s,self.cards),[1])
        for n in (3,4):
            s.want[n][4] = 51
            self.assertIsNone(targets.observed(s))
            s.want[n][4] = 50
        s.want[3][0] = "Idle"
        self.assertIsNone(targets.observed(s))

    def test_unrelated_question_and_unknown_stay_do_not_bind(self):
        s = self.s
        s.public.said["text"] = 88
        self.assertIsNone(targets.selection(s,self.cards))
        s.public.said["text"] = 94
        s.e.waiting = ("RunList",0,8,0,0)
        self.assertIsNone(targets.selection(s,self.cards))
        s.e.waiting = s.waiting
        s.seat.stays[4] = (15,0,16,41)
        self.assertIsNone(targets.selection(s,self.cards))

    def test_mixed_group_keeps_distinct_stays_after_grave_promotions(self):
        s = self.s
        s.want[:] = [["CardHappen",16400,70,11<<16,70],["CardLockon",0,3,0,0],
                     ["CardLockon",0,528,0,0],["CardLockon",0,528,0,0],["ChainSet",0,8,1,70]]
        s.asked[0]["end"] = 5
        self.f["chain"][0].update(zone=8,card=70,effect=11,now=[0,8,0],targets=[[0,3,0],[0,16,2]])
        self.f["pile_refs"] = [[2,14],[3,12]]
        s.arrivals.by_row = {2:s.seat.stays[4],3:s.seat.stays[2]}
        s.uids = [12]
        s.public.activating.update(zone=8,card=70,uid=12,effect=11)
        options = [[41,2,16],[60,10,3],[41,4,16]]
        for u,i in ((10,1),(4,2),(2,0)):
            if u==2:
                self.pile[:] = [2,4,6]
                self.assertIsNone(targets.observed(s))
                self.pile[:] = [2,6,4]
            proof = targets.observed(s)
            self.assertEqual(targets.selection(s,options),[i])
            s.public.locked.append(dict(slot=proof.next_target(s.cursor).published,uid=u))
            if u!=10:
                self.pile.remove(u)
                self.pile.append(u)
            s.uids.append(u)
            s.cursor += 1
        proof = targets.observed(s)
        self.assertIsNone(proof.next_target(s.cursor))
        self.pile[:] = [6,2,4]
        self.assertIsNone(targets.observed(s))
        self.pile[:] = [6,4,2]
        with patch.object(targets,"SERIES",{70:{7},41:{7},60:{7}}), \
                patch.object(targets,"XYZ_RANKS",{41:3,60:1}), \
                patch.object(targets,"XYZ_PRODUCTS",{(7,10):[88]}):
            self.assertEqual(targets.products(s,proof),[88])
            self.assertEqual(targets.eligibility(s,lambda *_:[14]),{14:88})
        s.public.locked[1]["uid"] = 2
        self.assertIsNone(targets.observed(s))

    def test_class_only_for_anonymous_extra_until_accepted(self):
        s = self.s
        with patch.object(targets,"TUNERS",{50}), patch.object(targets,"SYNCHROS",{90,91}), \
                patch.object(targets,"PRINTED",{50:(4097,0,1,2),41:(1,0,1,4),
                                                 90:(8193,0,1,7),91:(8193,0,1,6)}):
            self.assertEqual(targets.eligibility(s,lambda *_:[14]),{14:90})
            self.assertEqual(targets.eligibility(s,lambda *_:[]),{})
            self.names[14] = 90
            self.assertEqual(targets.eligibility(s,lambda *_:[14]),{})
            self.names[14] = 71
            s.cursor = s.asked[0]["end"]
            self.assertEqual(targets.eligibility(s,lambda *_:[14]),{})

    def equip(self):
        s = self.s
        s.waiting = s.e.waiting = ("WaitInput",9,59,0,0)
        s.e.side_effect = lambda fn,p,z,*args: (d.TARGET if fn=="DuelComGetCommandMask"
            else 3 if fn=="DuelGetCardNum" and z==16 else int((p,z,0) in self.cells))
        s.e.slots.return_value = [(0,3,0),(0,4,0)]
        s.want[:] = [["ChainStep",0,4,0,50],["CardMove",0,16544,16398,43],
                     ["CardEquip",1792,768,0,43],["ChainEnd",0,4,1,50]]
        s.asked[0]["end"] = 4
        self.f.update(pile_refs=[[1,16]],chain=[],equips=[[[0,7,0],[0,3,0]]])
        counts = [[0]*18,[0]*18]
        counts[0][7] = counts[0][3] = 1
        self.board.update(counts=counts,cards=[
            dict(player=0,locate=z,index=0,face_up=True,card_id=mid) for z,mid in ((7,43),(3,60))])
        s.arrivals.by_row = {1:s.seat.stays[6]}
        s.public.chain = [dict(number=1,player=0,zone=4,uid=8,state=1,card=50,
                               targets=[dict(slot=(0,16,2),uid=6)])]
        s.public.activating,s.public.resolving = None,1
        s.public.said = dict(text=1,mix=[[1,69],[5,43]])
        return s

    def test_public_equip_host_is_chosen_before_spell_placement(self):
        s = self.equip()
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        s.e.slots.return_value = [(0,4,0)]
        self.assertEqual(s.ways(),[])
        self.cells[1,2,0] = 11
        self.names[11] = 62
        self.f["equips"][0][1] = [1,2,0]
        self.board["counts"][1][2] = 1
        self.board["cards"][1].update(player=1,locate=2,card_id=62)
        s.e.slots.return_value = [(1,2,0),(0,4,0)]
        s.want[2][2] = 513
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,2,0,12)]])

    def test_equip_receipt_needs_its_source_location_and_link_in_one_interval(self):
        s = self.equip()
        options = {(0,3,0),(0,4,0)}
        for obj,k,v in ((s.asked[0],"end",3),(self.f,"log_at",2),(self.f,"pile_refs",[[1,14]]),
                        (s.public.chain[0]["targets"][0],"uid",4),(s.public.chain[0],"state",2),
                        (s.public.said,"mix",[[5,41]])):
            with patch.dict(obj,{k:v}):
                self.assertIsNone(targets.equip_host(s,options))
        for i,k in ((1,2),(1,3),(2,1),(2,4),(3,3)):
            s.want[i][k] ^= 1
            self.assertIsNone(targets.equip_host(s,options))
            s.want[i][k] ^= 1
        self.cells[0,7,0] = 14
        self.assertIs(targets.equip_host(s,options),False)

    def test_unchanged_equip_must_match_both_endpoints(self):
        s = self.equip()
        for obj,k,v in ((self.f,"equips",[[[0,7,0],[0,4,0]]]),(self.f,"chain",s.public.chain),
                        (self.board["cards"][0],"card_id",50),(self.board["cards"][1],"card_id",50),
                        (self.board["cards"][1],"face_up",False)):
            with patch.dict(obj,{k:v}):
                self.assertEqual(s.ways(),[])
        with patch.dict(s.public.said,text=2):
            self.assertIsNone(targets.equip_host(s,{(0,3,0)}))
        s.want.append(["CardEquip",1792,1024,0,43])
        self.f["equips"][0][1] = [0,4,0]
        self.board["cards"].append(dict(player=0,locate=4,index=0,face_up=True,card_id=50))
        self.board["counts"][0][4] = 1
        s.asked[0]["end"] += 1
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        s.want[-1][4] = 51
        self.assertEqual(s.ways(),[])
        s.want[-1] = s.want[2].copy()
        self.assertEqual(s.ways(),[])
        self.f["equips"][0][1] = [0,3,0]
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])

    def test_select_the_original_equip_host_before_control_changes(self):
        s = self.equip()
        s.want.append(["CardMove",1<<16,49158,49153,60])
        s.asked[0]["end"] += 1
        self.board["counts"][0][3] = 0
        self.board["counts"][1][0] = 1
        self.board["cards"][1].update(player=1,locate=0,turned=True)
        self.f["equips"][0][1] = [1,0,0]
        options = {(0,3,0),(0,4,0)}
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        self.assertIs(targets.equip_host(s,{(1,0,0)}),False)
        for obj,k,v in ((self.f,"equips",[[[0,7,0],[0,3,0]]]),(self.board["cards"][1],"card_id",61),
                        (self.board["cards"][1],"face_up",False),(self.board["cards"][1],"turned",False),
                        (self.cells,(1,0,0),10)):
            with patch.dict(obj,{k:v}):
                self.assertFalse(targets.equip_host(s,options))
        for k in (2,3,4):
            s.want[-1][k] ^= 1
            self.assertFalse(targets.equip_host(s,options))
            s.want[-1][k] ^= 1
        s.want[-1][2:4] = 16390,16385
        with patch.dict(self.board["cards"][1],turned=False):
            self.assertFalse(targets.equip_host(s,options))
        s.want[-1][2:4] = 49158,49153
        self.board["counts"][0][3] = 1
        self.assertFalse(targets.equip_host(s,options))
        s.want.append(["CardFlipTurn",16390,1,0,60])
        s.asked[0]["end"] += 1
        self.board["cards"].append(dict(player=0,locate=3,index=0,face_up=True,card_id=60,turned=False))
        self.assertFalse(targets.equip_host(s,options))

    def test_a_closing_frame_does_not_publish_a_separate_equipment_table(self):
        s = self.equip()
        del self.f["equips"]
        self.assertEqual(s.ways(),[])
        s.want.append(["DuelEnd",1,1,0,0])
        s.asked[0].update(end=len(s.want),ask=s.want[-1][:4])
        self.f["ask"] = s.asked[0]["ask"]
        frame = s.asked[0]["said"][0]["frame"]
        frame["window"] = "DuelEnd"
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        with patch.dict(self.f,equips=[]):
            self.assertEqual(s.ways(),[])
        with patch.dict(self.board["cards"][1],card_id=51):
            self.assertEqual(s.ways(),[])
        s.want.insert(-1,["CardMove",0,16390,16416,60])
        s.asked[0]["end"] += 1
        self.board["cards"].pop()
        self.board["counts"][0][3] = 0
        self.assertEqual(s.ways(),[])
        s.want.insert(-2,["CardEquip",1792,1024,0,43])
        s.asked[0]["end"] += 1
        self.board["counts"][0][4] = 1
        self.board["cards"].append(dict(player=0,locate=4,index=0,card_id=50,face_up=True))
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        s.want[4:4] = [["CardMove",0,16392,16480,50],["CardMove",3<<16,30,16392,61]]
        s.asked[0]["end"] += 2
        self.board["cards"][-1]["card_id"] = 61
        self.assertEqual(s.ways(),[[("DuelComDoCommand",0,3,0,12)]])
        self.board["counts"][0][4] = 2
        self.assertEqual(s.ways(),[])
        self.board["counts"][0][4] = 1
        frame["window"] = "RunDialog"
        self.assertEqual(s.ways(),[])

    def test_public_spell_reference_is_limited_to_shared_group(self):
        with patch.object(targets,"TUNERS",set()), patch.object(targets,"PRINTED",{41:(2,0,0,0)}), \
                patch.object(targets,"SERIES",{50:{13},41:{13,14},90:{13},91:{14}}), \
                patch.object(targets,"XYZ_LISTED",{41:{90,91}}):
            self.assertEqual(targets.products(self.s,targets.observed(self.s)),[90])
