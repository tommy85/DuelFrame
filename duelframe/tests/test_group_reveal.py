"""Project a simultaneous, public search without guessing a hidden deck order."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from duelframe.md.request import DECK, HAND
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove
from duelframe.room.tell import ADDED,Teller


class GraveReturn(TestCase):
    def setUp(self):
        self.script = {"deck_order":{"50":"target"}}
        self.effects = {"cards":{"50":{"11":None}},"purposes":{"50":{"-":[[501,506],[]]}}}
        for name,value in (("scripts",self.script),("lookup",(self.effects,None))):
            fake = patch("duelframe.room.tell."+name,return_value=value)
            self.addCleanup(fake.stop)
            fake.start()

    def make(self, owner=1, first=1):
        t = Teller(SimpleNamespace(art={},md={5:50,6:60,7:70}))
        t.field = Field(first)
        t.chain_cards[1] = (owner,7,50,11)
        self.old = Card(60,wire.OPEN,arrival=3)
        self.second = Card(60,wire.OPEN,arrival=4)
        t.field.pile(owner,16).extend([self.old,self.second])
        t.field.pile(owner,HAND).append(Card(70))
        side = 257*owner
        move = PublicMove(["CardMove",0,16480+owner,90+owner,6])
        move.entry = 3
        t.rows = [["ChainRun",side,7,1,5],["ChainStep",side,7,0,5],move,
                  ["CardLockon",owner,269,2,6],["ChainEnd",side,7,1,5],["HandShuffle",owner,0,0,0]]
        return t

    def test_public_move_supplies_the_old_copy_and_its_hand_slot(self):
        for owner in (0,1):
            for viewer in (0,1):
                for first in (0,1):
                    t = self.make(owner,first)
                    out = t.hear([(r,None) for r in t.rows],0,{},dict(my_player=viewer),final=True)
                    self.assertEqual([m[0] for m in out],[72,50,33,73,74])
                    self.assertEqual(out[1][5:13],bytes([owner^first,16,0,5,owner^first,2,1,10]))
                    self.assertEqual(int.from_bytes(out[1][1:5],"little"),60 if owner==viewer else 0)
                    self.assertEqual(t.field.pile(owner,16),[self.second])
                    self.assertIs(t.field.pile(owner,HAND)[1],self.old)
                    self.assertEqual(self.old.code,60 if viewer==owner else 0)

    def test_old_recording_keeps_its_extra_display(self):
        t = self.make()
        t.conversion_version = 13
        out = t.hear([(r,None) for r in t.rows],0,{},dict(my_player=1),final=True)
        self.assertEqual([m[0] for m in out],[72,50,31,73,33,74])

    def test_unknown_script_or_different_target_keeps_the_confirmation(self):
        for table,key,value in ((self.script,"deck_order",{}),(self.script,"deck_order",{"50":"unchanged"}),
                                (self.effects,"cards",{"50":{"12":None}}),
                                (self.effects,"purposes",{"50":{"-":[[501],[506]]}})):
            with patch.dict(table,{key:value}):
                t = self.make()
                out = t.hear([(r,None) for r in t.rows],0,{},dict(my_player=0),final=True)
                self.assertEqual([m[0] for m in out],[72,50,31,73,33,74])

    def test_no_fold_across_missing_evidence_or_a_second_display(self):
        for change in (lambda t:t.rows.pop(), lambda t:t.rows.insert(4,t.rows[3]),
                       lambda t:t.rows[3].__setitem__(4,7),lambda t:t.rows[3].__setitem__(2,13),
                       lambda t:t.rows[4].__setitem__(3,2),lambda t:t.rows[5].__setitem__(1,0),
                       lambda t:t.rows[2].__setitem__(2,31),lambda t:t.rows[2].__setitem__(3,27),
                       lambda t:setattr(t.rows[2],"entry",0),lambda t:setattr(self.old,"code",0),
                       lambda t:setattr(self.second,"arrival",3),lambda t:t.disabled.add(1),
                       lambda t:t.negated.add(1),lambda t:t.staying.add((1,16,60,3))):
            t = self.make()
            t.resolving = t.applied_link = 1
            t.running_link = (1,7,50)
            change(t)
            self.assertIsNone(t.public_grave_return(2))


class GroupReveal(TestCase):
    def setUp(self):
        self.rules = {"resolution_groups":{"50":[[1,506,2],[1,519,2]]}}
        names = {"cards":{"50":{"12":1}}}
        for key,return_value in (("scripts",self.rules),("lookup",(names,None))):
            mock = patch("duelframe.room.tell."+key,return_value=return_value)
            self.addCleanup(mock.stop)
            mock.start()

    def make(self,viewer=1,first=1,barrier=False):
        t = Teller(SimpleNamespace(art={},md={5:50,6:60,7:70}))
        t.me,t.field,t.out = viewer,Field(first),[b"earlier"]
        t.resolving = t.applied_link = 2
        t.running_link = (1,3,50)
        t.chain_cards = {2:(1,3,50,12)}
        t.rows=[]
        player=t.player(1)
        for k in range(2):
            t.field.put(Card(10+k),1,HAND,wire.CLOSED)
            t.field.put(Card(),1,DECK,wire.CLOSED)
        t.ChainStep(0,257,3,0,5)
        for i,mid in enumerate((6,7),2):
            if barrier and i==3:
                t.rows.append(("Idle",0,0,0,0))
            name = t.code(mid)
            t.rows.append(["CardMove",ADDED<<16,1 | DECK<<1,1 | HAND<<1 | i<<6,mid if viewer else 0])
            t.rows.append(["CardLockon",1,HAND | i<<8,2,mid])
            t.field.pile(1,DECK).pop()
            t.field.put(Card(name if viewer else 0),1,HAND,wire.CLOSED)
            t.say(wire.MOVE,"I4B4BI",name if viewer else 0,player,wire.DECK,15-i,8,player,wire.HAND,i,10,64)
            t.say(wire.CONFIRM_CARDS,"3BI3B",1-player,0,1,name,player,wire.HAND,i)
        t.rows.extend([["DeckShuffle",1,0,0,0],["ChainEnd",257,3,2,5],["HandShuffle",1,0,0,0]])
        return t

    def test_both_public_views_see_one_group_and_keep_the_move_identity_policy(self):
        for me in (0,1):
            for first in (0,1):
                for idle in (False,True):
                    t=self.make(me,first,idle)
                    unchanged=deepcopy(t.rows)
                    moves=t.out[1::2]
                    self.assertTrue(t.search_disclosure(len(t.rows)-3,1))
                    self.assertEqual(t.rows,unchanged)
                    p=t.player(1)
                    group=wire.say(31,"3BI3BI3B",1-p,0,2,60,p,2,2,70,p,2,3)
                    self.assertEqual(t.out,[b"earlier",*moves,group])
                    self.assertEqual([int.from_bytes(m[1:5],"little") for m in moves],
                                     [60,70] if me else [0,0])
                    t.HandShuffle(0,1,0,0,0)
                    if not me:
                        self.assertTrue(all(x.code==0 for x in t.field.pile(1,HAND)))

    def test_no_join_across_a_real_event_conflict_or_old_conversion(self):
        for change in (
                lambda t:setattr(t,"conversion_version",4), lambda t:t.disabled.add(2),
                lambda t:t.negated.add(2),lambda t:setattr(t,"applied_link",None),
                lambda t:t.chain_cards.update({2:(1,3,50,13)}),
                lambda t:t.rows.insert(2,["CardLockon",1,13,2,6]),
                lambda t:t.rows.insert(2,["Idle",0,0,0,0]),
                lambda t:t.rows.insert(2,("Idle",1,0,0,0)),
                lambda t:t.rows[0].__setitem__(1,0),
                lambda t:t.rows[3].__setitem__(4,6),
                lambda t:t.rows[-2].__setitem__(3,3),
                lambda t:t.rows[-1].__setitem__(1,0),
                lambda t:t.out.insert(-2,b"question"),
                lambda t:t.out.__setitem__(-1,t.out[-3]),
                lambda t:t.out.__setitem__(-2,t.out[1]),
                lambda t:t.field.pile(1,HAND).pop()):
            t=self.make()
            change(t)
            before=deepcopy(t.out)
            self.assertFalse(t.search_disclosure(len(t.rows)-3,1))
            self.assertEqual(t.out,before)

    def test_requires_both_reveals_at_their_actual_slots(self):
        for field,value in ((0,"CardHappen"),(1,0),(2,HAND),(3,0),(4,0)):
            t=self.make(0)
            t.rows[3][field]=value
            self.assertFalse(t.search_disclosure(len(t.rows)-3,1))
        self.rules.clear()
        self.assertFalse(self.make().search_disclosure(4,1))

    def test_tail_of_a_longer_search_is_not_a_fixed_pair(self):
        for idle in ([],[("Idle",0,0,0,0)]):
            t=self.make()
            t.rows[:0]=[["CardMove",ADDED<<16,31,91,5],["CardLockon",1,HAND | 1<<8,2,5],*idle]
            t.out[1:1]=[wire.say(wire.MOVE,"I4B4BI",50,0,1,14,8,0,2,1,10,64),
                        wire.say(wire.CONFIRM_CARDS,"3BI3B",1,0,1,50,0,2,1)]
            before=deepcopy(t.out)
            self.assertFalse(t.search_disclosure(len(t.rows)-3,1))
            self.assertEqual(t.out,before)
        for counts in ((1,3),(2,3),(3,2)):
            t=self.make()
            t.before_search=(2,t.chain_cards[2],*counts)
            self.assertFalse(t.search_disclosure(4,1))

    def test_detach_from_own_host_can_return_to_either_owner(self):
        for player in (0,1):
            for owner in (0,1):
                t=self.make()
                t.rows.insert(0,["CardMove",0,1<<14 | 1<<6 | 6 | player,1<<14 | 32 | owner,6])
                self.assertEqual(t.search_disclosure(5,1),player==1)
