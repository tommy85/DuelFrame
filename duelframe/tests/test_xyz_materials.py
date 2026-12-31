"""One native answer can commit a complete forced group of visible materials."""
from types import SimpleNamespace as Obj
from unittest.mock import patch
import unittest

from duelframe import Cards
from duelframe.md.request import CANCEL, SPECIAL
from duelframe.room import wire
from duelframe.room.ask import Question
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.room.xyz_materials import Group
from duelframe.room.seat import Seat
from tools.mf_runtime_room_asks import xyz_procedure


class SummonMaterial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def question(self, ids=(20574,20572), host=20577):
        t = Teller(self.cards)
        t.me,t.field,t.out,t.slots,t.board = 1,Field(1),[],{},dict(turn_player=1)
        data = dict(prompt="WaitInput",subtype=8,me=1,selection=None,cards=[],actions=[],counts=[[0]*18 for _ in range(2)])
        semantic = []
        for zone,mid in enumerate(ids,2):
            at = (1,zone,0)
            code = t.code(mid)
            t.slots[at] = t.field.put(Card(code),1,zone,1)
            data["counts"][1][zone]=1
            data["cards"].append(dict(player=1, locate=zone, index=0, card_id=mid,
                                      face_up=True, turned=False, level=4, rank=0, overlay=0))
            data["actions"].append(dict(api="target",args=[*at,12],card_id=mid,text_id=0))
            semantic.append((15,0,code,None,at,"target",(*at,12)))
        data["actions"].append(dict(api="pass",args=[],card_id=0,text_id=0))
        semantic.append((15,CANCEL,0,None,None,"pass",()))
        now = Obj(data=data,semantic=semantic,chosen=[],before=0,pendulum=None,menu=[[0]*6 for _ in semantic])
        source = t.code(host)
        offered = self.cards.idx(source)
        convert = Obj(going=False,picks=[],limit=False,summon=offered,summoned=source,
                      last=(11,SPECIAL,offered,(1,14,0)))
        facts = dict(ask=["WaitInput",8,host,2],said=dict(text=385,mix=[]),
                     log_at=34,log=[],chain=[],locked=[],activating=None,resolving=None)
        q=Question.__new__(Question)
        q.tell,q.me,q.now,q.frame,q.convert,q.facts,q.places,q.messages=t,0,now,dict(msg=15,context=[0,0,1,2,1,0,0,0],aux=[0]*1000),convert,facts,{},[]
        q.xyz_source = (1,host,(1,14,0))
        q.ops,q.leave,q.finish,q.actions=[x[1] for x in semantic],len(ids),None,data["actions"]
        return q

    def test_native_packet_accepts_both_orders_and_preserves_the_original_rows(self):
        for order in ([0,1],[1,0]):
            q = self.question()
            respond = q.cards()
            self.assertEqual([p.hex() for p in q.messages],
                             ["02030001020000","0f0001020202adbb830000040201cdf1220200040301"])
            for bad in (bytes([2,1,1]),bytes([1,0]),bytes([2,0,2]),bytes([2,0])):
                with self.assertRaises(ValueError):
                    respond(bad)
            self.assertEqual(respond(bytes([2,*order])),(order[0],()))
            self.assertEqual([x[0] for x in q.xyz_group.cards],[2+i for i in order])
            q=self.question()
            self.assertEqual(q.cards()(bytes([255]*4)),(2,()))
            self.assertFalse(hasattr(q,"xyz_group"))

    def optional(self, n=3):
        q=self.question((20574,20573,20572,20572)[:n])
        q.facts.update(blocked=[],field=[dict(at=[1,r["locate"]],current_id=r["card_id"],negated=False,
                                              effects=[],under=[]) for r in q.now.data["cards"]])
        return q

    @staticmethod
    def next_window(q, positions, finish):
        now=Obj(data=q.now.data.copy(),semantic=[q.now.semantic[i] for i in positions])
        now.data["actions"]=[q.actions[i] for i in positions]
        f=dict(q.facts,ask=["WaitInput",8,20577,4 if finish else 2])
        if finish:
            now.data["actions"].insert(0,dict(api="finish",args=[],card_id=0,text_id=0))
            now.semantic.insert(0,(15,0,0,None,None,"finish",()))
        return now,f

    def test_select_two_or_three_and_follow_actual_finish_row(self):
        for n in (2,3):
            q=self.optional()
            choose=q.cards()
            self.assertEqual(q.messages[-1].hex(),"0f0001020303adbb83000004020156444e0400040301cdf1220200040401")
            for b in (bytes([1,2]),bytes([2,0,0]),bytes([4,1,0,2,3])):
                with self.assertRaises(ValueError):
                    choose(b)
            self.assertEqual(choose(bytes([n,2,0,1][:n+1])),(2,()))
            r=Obj(materials=[(4,35844557)])
            now,f=self.next_window(q,[1,0],False)
            pick,plan=q.xyz_group.advance(now,f,q.tell,r)
            self.assertEqual(pick,1)
            r.materials.append((2,8633261))
            now,f=self.next_window(q,[1],True)
            self.assertEqual(plan.advance(now,f,q.tell,r),(0 if n==2 else 1,None))
            for rows in (now.semantic,now.data["actions"]):
                rows.reverse()
            self.assertEqual(plan.advance(now,f,q.tell,r),(1 if n==2 else 0,None))
            for rows in (now.semantic,now.data["actions"]):
                rows.pop()
            self.assertIsNone(plan.advance(now,f,q.tell,r))
            now,f=self.next_window(q,[1],False)
            self.assertIsNone(plan.advance(now,f,q.tell,r))

    def test_no_explicit_finish_after_selecting_the_procedure_maximum(self):
        q=self.optional()
        with patch("duelframe.room.xyz_materials.scripts",return_value={"xyz":{"7511613":[4,2,2]}}):
            choose=q.cards()
            self.assertEqual(q.messages[-1][:6],bytes([15,0,1,2,2,3]))
            with self.assertRaises(ValueError):
                choose(bytes([3,0,1,2]))
            self.assertEqual(choose(bytes([2,0,2])),(0,()))
        now,f=self.next_window(q,[1,2],False)
        self.assertEqual(q.xyz_group.advance(now,f,q.tell,Obj(materials=[(2,8633261)])),(1,None))

    def test_optional_order_rechecks_unpicked_cards_and_affected_materials(self):
        q=self.optional(4)
        self.assertEqual(q.cards()(bytes([2,0,3])),(0,()))
        now,f=self.next_window(q,[1,2,3],False)
        r=Obj(materials=[(2,8633261)])
        self.assertEqual(q.xyz_group.advance(now,f,q.tell,r)[0],2)
        for field,value in (("effects",[1]), ("under",[1]),("current_id",0),("negated",True)):
            with patch.dict(f["field"][1],{field:value}):
                self.assertIsNone(q.xyz_group.advance(now,f,q.tell,r))
                self.assertIsNone(Group.read(q,[0,1,2,3],q.listing([0,1,2,3])))
        with patch.dict(f,blocked=[1]):
            self.assertIsNone(q.xyz_group.advance(now,f,q.tell,r))
        with patch.dict(now.data["actions"][1],args=[1,5,0,12]):
            self.assertIsNone(q.xyz_group.advance(now,f,q.tell,r))

    def test_same_name_three_materials_use_field_positions_not_card_codes(self):
        q=self.question((20574,20574,20572))
        with patch("duelframe.room.xyz_materials.scripts",return_value={"xyz":{"7511613":[4,3,3]}}):
            self.assertEqual(q.cards()(bytes([3,1,0,2])),(1,()))
        now = q.now
        def keep(indices):
            now.semantic = [now.semantic[i] for i in indices]
            now.data["actions"] = [now.data["actions"][i] for i in indices]
        reader = Obj(materials=[(3,8633261)])
        keep([2,0])
        next_pick,group = q.xyz_group.advance(now,q.facts,q.tell,reader)
        self.assertEqual(next_pick,1)
        reader.materials.append((2,8633261))
        keep([0])
        self.assertEqual(group.advance(now,q.facts,q.tell,reader),(0,None))

    def test_a_different_material_or_changed_chain_invalidates_the_remainder(self):
        q=self.question()
        q.cards()(bytes([2,0,1]))
        q.now.semantic=q.now.semantic[1:2]
        q.now.data["actions"]=q.now.data["actions"][1:2]
        reader=Obj(materials=[(2,8633261)])
        def check():
            return q.xyz_group.advance(q.now,q.facts,q.tell,reader)
        self.assertEqual(check(),(0,None))
        for key,value in (("log_at",35),("log",[["Idle",0,0,0,0]]),("resolving",1),
                          ("ask",["WaitInput",8,991,2])):
            with patch.dict(q.facts,{key:value}):
                self.assertIsNone(check())
        with patch.dict(q.now.data["actions"][0],args=[1,2,0,12]):
            self.assertIsNone(check())
        for key,value in (("card_id",20572),("level",3),("face_up",False),("turned",True),("overlay",1)):
            with patch.dict(q.now.data["cards"][0],{key:value}):
                self.assertIsNone(check())
        reader.materials=[(3,8633261)]
        self.assertIsNone(check())

    def test_no_combining_without_a_literal_bound_and_matching_public_cards(self):
        q=self.question()
        def match():
            return Group.read(q,[0,1],q.listing([0,1]))
        self.assertIsNotNone(match())
        for source in (None,(1,100),(0,20577),(1,20577,(1,14,1))):
            with patch.object(q,"xyz_source",source):
                self.assertIsNone(match())
        for table in ({},{"xyz":{"7511613":[4,3,3]}},{"xyz":{"7511613":[1,2,2]}}):
            with patch("duelframe.room.xyz_materials.scripts",return_value=table):
                self.assertIsNone(match())
        for key,value in (("level",5),("overlay",1),("face_up",False),("card_id",0)):
            with patch.dict(q.now.data["cards"][0],{key:value}):
                self.assertIsNone(match())
        q.tell.conversion_version=1
        self.assertIsNone(match())
        q=self.question((20574,20574,20572))
        self.assertIsNone(Group.read(q,[0,1,2],q.listing([0,1,2])))

    def test_only_a_matching_submit_correlates_the_original_summon(self):
        action = dict(api="command",args=[1,14,1,2],card_id=20577,text_id=0)
        for seq,choice,kind,expected in ((10,0,"Submitted",(1,20577,(1,14,0))),(10,1,"Submitted",None),
                                         (11,0,"Submitted",None),(10,0,"Picked",None)):
            seat = Seat(self.cards,[],[])
            seat.seq,seat.given,seat.open = seq,(9,0),seat.stand()
            seat.teller.me = 1
            seat.open.reader.last = (11,SPECIAL,7511613,(1,14,0),None,"command",(1,14,1,2))
            seat.said = dict(seq=9,armed=True,frame=dict(window="WaitInput",subtype=2,choices=[action]))
            seat.settle([dict(name=kind,request=9,choice=choice)])
            self.assertEqual(seat.xyz_source,expected)

    def test_material_plan_requires_each_matching_receipt(self):
        q=self.question()
        q.cards()(bytes([2,1,0]))
        for seq,choice,kind in ((10,1,"Submitted"),(10,0,"Submitted"),(11,1,"Submitted"),(10,1,"Picked")):
            seat=Seat(self.cards,[],[])
            seat.seq,seat.given,seat.open=seq,(9,1),seat.stand()
            seat.open.xyz_group=q.xyz_group
            seat.settle([dict(name=kind,request=9,choice=choice)])
            good = seq==10 and choice==1 and kind=="Submitted"
            self.assertEqual(seat.standing.xyz_group,q.xyz_group if good else None)

    def test_standard_xyz_only(self):
        def parse(expr):
            return xyz_procedure(100,"local s,id,o=GetID()\nfunction s.initial_effect(c)\n"+expr+"\nend")
        self.assertEqual(parse("aux.AddXyzProcedure(c,nil,4,2,nil,nil,99)"),[4,2,99])
        self.assertEqual(parse("-- material\n aux.AddXyzProcedure(c, nil, 7, 3)"),[7,3,3])
        for other in ("c,nil,4,1","c,nil,lv,2","c,nil,4,2,s.alt,100,99",
                      "c,s.filter,4,2","c,nil,4,3,nil,nil,2"):
            self.assertIsNone(parse("aux.AddXyzProcedure("+other+")"))
        for line in ("-- aux.AddXyzProcedure(c,nil,4,2)","aux.AddXyzProcedureLevelFree(c,nil,nil,2,2)",
                     "if ok then aux.AddXyzProcedure(c,nil,4,2) end",
                     "aux.AddXyzProcedure(c,nil,4,2)\naux.AddXyzProcedure(c,nil,4,3)"):
            self.assertIsNone(parse(line))

        ok="local s,id,o=GetID()\nfunction s.initial_effect(c)\naux.AddXyzProcedure(c,nil,4,2)\nend"
        self.assertEqual(xyz_procedure(100,ok.replace("function s.","function c100.")),[4,2,2])
        self.assertIsNone(xyz_procedure(101,ok.replace("function s.","function c100.")))
        for bad in ("if cond then\n"+ok+"\nend",ok+"\ns.initial_effect=s.alt",
                    "[=[\n"+ok+"\n]=]","--[=[\n"+ok+"\n]=]",ok+"\nlocal r='literal'"):
            self.assertIsNone(xyz_procedure(100,bad))
