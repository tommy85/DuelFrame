"""A viewer may learn the movement of a revealed group but not its order."""
import unittest
from types import SimpleNamespace as Obj

from duelframe import Cards
from duelframe.deck_display import remainder
from duelframe.md_prompts import ORDER
from duelframe.room import deck_order as room, wire
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller
from duelframe.shadow import deck_order as shadow, display, engine


class PublicReturn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()
        cls.ids = list(cls.cards.md)[:8]

    def sample(self, p=0):
        self.owner = p
        self.viewer = 1-p
        a,b,c,x,source = self.ids[:5]
        self.known = [a,b,a,c]
        self.remaining = [a,a,c]
        self.actor = (p, 2, self.cards.name_code(source))
        self.log = [
            ["ChainRun",257*p,2,1,source], ["ChainStep",257*p,2,0,source],
            *[["CardLockon",p,i<<8|engine.DECK,2,n]for i,n in enumerate(self.known)],
            ["CardMove",3<<16,engine.DECK<<1|p,16386|p,b],
            ["RunSpSummon",16386|p,0,0,b], ["CutinSuccess",p,0,132,b],
            ["ChainEnd",257*p,2,1,source]]
        self.before = tuple(i+p for i in (12,16,18,20,22,24))
        handles = [12+p,14+p,16+p,18+p]
        names = dict(zip(handles,self.known))
        self.offered = [[names[u],u,engine.DECK,0,2052,0]for u in self.before[:3]]
        menu = dict(multi=1,min=3,max=3,items=self.offered)
        cmd = ("RunList",p,9,0,p)
        self.shadow = Obj(me=self.viewer,him=p,want=self.log,cursor=9,waiting=cmd,card=names.get,
                          e=Obj(waiting=cmd,list=lambda:menu),pile=lambda *_:self.before,
                          uids=[0,0,*handles,handles[1],0,0,0], seat=Obj(public_bottoms={}),
                          trail=[("DeckReset",p,engine.DECK,0)]*3 + [("CardUpdate",0,0,0), ("ChainEnd",257*p,2,1)],
                          public=Obj(said=dict(text=ORDER,mix=[]),resolving=1))
        self.facts = dict(log=self.log, log_at=0, deck_resets=[[9,p,1,3]])
        t = self.t = Teller(self.cards)
        t.me,t.field,t.out = self.viewer,Field(0),[]
        t.applied_link = t.resolving = 1
        t.running_link = self.actor
        t.chain_cards[1] = (*self.actor,13)
        self.rest = [Card(0,8),Card(t.code(x),8),Card(0,8)]
        self.group = [Card(t.code(n),8) for n in reversed(self.remaining)]
        t.field.pile(p,engine.DECK).extend(self.rest + self.group)
        t.rows = room.annotate(self.log,0,{9:(p,1,3,6)})

    def calls(self, indices):
        return [("DuelListSetCardExData",i,k+1) for k,i in enumerate(indices)] + [("DuelListSetIndex",3)]

    def test_different_orders_emit_identical_anonymous_movements(self):
        for p in (0,1):
            for order in ((1,2,0),(2,0,1),(0,1,2)):
                self.sample(p)
                s = self.shadow
                proof = shadow.public_submission(s,self.calls(order))
                self.assertIsNotNone(proof)
                s.pile = lambda *_: self.before[3:] + tuple(self.before[i] for i in order)
                shadow.observe_public(s,proof)
                s.cursor += 1
                report = {}
                shadow.report_public(s,self.facts,report)
                self.assertEqual(display.events(report),[dict(name="PublicDeckBottom",log_at=9,player=p,link=1,count=3,size=6)])
                self.t.ChainEnd(9,*self.log[9][1:])
                packets = [m for m in self.t.out if m[0]==wire.MOVE]
                expected = []
                for i,j in ((5,5),(4,4),(3,3),(5,0),(5,0),(5,0)):
                    expected.append(wire.say(wire.MOVE,"I4B4BI",0,p,wire.DECK,i,8,p,wire.DECK,j,8,0))
                self.assertEqual(packets, expected)
                pile = self.t.field.pile(p,engine.DECK)
                self.assertEqual(pile[3:],self.rest)
                self.assertTrue(all(not c.code and c not in self.group for c in pile[:3]))
                self.assertFalse(set(engine.service_frame({"facts":self.facts})["facts"]) & {"deck_resets"})

    def test_mixed_closed_positions_do_not_disclose_the_sort_order(self):
        for p in (0,1):
            expected = None
            for index in range(3):
                self.sample(p)
                self.group[index].position = wire.CLOSED
                self.t.ChainEnd(9,*self.log[9][1:])
                moves = [m for m in self.t.out if m[0]==wire.MOVE]
                self.assertEqual(len(moves),6)
                self.assertTrue(all(m[1:5]==bytes(4) and m[8]==m[12]==8 for m in moves))
                if expected is not None:
                    self.assertEqual(moves,expected)
                expected = moves
            self.sample(p)
            self.t.conversion_version = 14
            self.group[0].position = wire.CLOSED
            with self.assertRaisesRegex(ValueError,"inconsistent public deck return"):
                self.t.ChainEnd(9,*self.log[9][1:])

    def test_local_shape_or_one_sided_evidence_alone_never_creates_a_marker(self):
        self.sample()
        s = self.shadow
        result = {}
        shadow.report_public(s,self.facts,result)
        self.assertFalse(result)
        proof = shadow.public_submission(s,self.calls([0,1,2]))
        shadow.observe_public(s,proof)
        self.assertFalse(s.seat.public_bottoms)
        s.pile = lambda *_: self.before[3:]+self.before[:3]
        full = s.trail
        for short_or_long in (full[:3], full[1:], [full[0], *full], full + [full[0]]):
            s.trail = short_or_long
            shadow.observe_public(s,proof)
            self.assertFalse(s.seat.public_bottoms)
        s.seat.public_bottoms[9] = (9,0,1,3,6)
        s.cursor += 1
        true, wrong = [9,0,1,3], [9,0,1,2]
        for invalid in ((), [[9,1,1,3]], [wrong], [[9,0,True,3]], [[8,0,1,3]],
                        [true,wrong], [wrong,true], [true,true], [true, [8,0,1,2]], [true, []]):
            shadow.report_public(s,dict(self.facts,deck_resets=invalid),result)
            self.assertFalse(result)

    def test_no_anonymous_move_for_unknown_group_or_broken_link(self):
        for kind in ("owner","display","unseen","stale","duplicate","slot","changed","step"):
            self.sample()
            s = self.shadow
            if kind == "owner": s.him = 1
            if kind == "display": self.log[3][2] = self.log[2][2]
            if kind == "unseen": self.log[6][4] = 0
            if kind == "stale": s.public.resolving = 2
            if kind == "duplicate": s.uids[4] = s.uids[2]
            if kind == "slot": self.offered[0][1] = 16
            if kind == "changed": self.log[9][4] = self.ids[-1]
            if kind == "step": self.log[1][0] = "DeckShuffle"
            with self.subTest(kind=kind):
                self.assertIsNone(shadow.public_submission(s,self.calls([0,1,2])))
        self.sample()
        self.assertIsNone(shadow.public_submission(self.shadow,self.calls([0,0,2])))
        self.assertIsNone(remainder(self.log,7,0))
        with self.assertRaises(ValueError):
            room.annotate(self.log,0,{9:(0,1,2,6)})

    def test_invalid_suffix_or_previously_unordered_display_never_proves_a_return(self):
        from duelframe.room.seat import PublicMove
        for uid in (0,14,15):
            self.sample()
            self.before = self.before[:3] + (uid,) + self.before[4:]
            self.assertIsNone(shadow.public_submission(self.shadow,self.calls([1,2,0])))
        for marker in ("blind_display","selected_display"):
            self.sample()
            self.log[3] = PublicMove(self.log[3])
            setattr(self.log[3], marker, (2,0,1,4))
            with self.assertRaises(ValueError):
                room.annotate(self.log,0,{9:(0,1,3,6)})

    def test_wrong_view_and_inconsistent_cards_fail_before_writing_anything(self):
        for kind in ("wrong seat","invalid link","other code","wrong position","disabled"):
            self.sample()
            t = self.t
            if kind == "wrong seat": t.me = 0
            if kind == "invalid link": t.applied_link = 2
            if kind == "other code": self.group[0].code = 0
            if kind == "wrong position": self.group[0].position = 1
            if kind == "disabled": t.disabled.add(1)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                t.ChainEnd(9,*self.log[9][1:])
            self.assertFalse(t.out)
            self.assertEqual(t.field.pile(0,engine.DECK),self.rest+self.group)
