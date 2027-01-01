"""Public effect order must travel with the response, including during replay."""
import struct
import tempfile
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import patch

from duelframe import Cards, catalog
from duelframe.md.view import ACTIVATE
from duelframe.md.request import SPECIAL
from duelframe.room import record, wire
from duelframe.room.ask import Question, Step, IDLE, SUMMON, TURN, SET, LAY
from duelframe.room.field import Card, Field
from duelframe.room.tell import Teller


class CommandOrder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = Cards.load()

    def make(self, hand_first=True):
        t = Teller(self.cards)
        t.field, t.me, t.out = Field(1),1,[]
        a, b = Card(32353566), Card(70368879)
        if hand_first:
            t.field.put(b,1,13,wire.CLOSED)
        t.field.put(a,1,12,wire.OPEN)
        if not hand_first:
            t.field.put(b,1,13,wire.CLOSED)
        t.slots = {(1,12,0):t.field.place(a), (1,13,0):t.field.place(b)}
        q = Question.__new__(Question)
        q.tell, q.me, q.ops, q.messages = t,0,[ACTIVATE]*2,[]
        q.now = Obj(semantic=[(11,ACTIVATE,x.code,slot) for x,slot in zip((a,b),t.slots)])
        q.lines = lambda i: [((a.code*16,0)[i],())]
        q.phases = lambda: {3:2}
        return q

    def test_field_spell_activation_keeps_hand_effect_first_and_maps_the_response(self):
        q = self.make()
        reply = q.idle()
        expected = bytes([11,0,0,0,0,0,0,2])
        expected += struct.pack("<I3BI",70368879,0,2,0,0)
        expected += struct.pack("<I3BI",32353566,0,8,5,32353566*16)
        self.assertEqual(q.messages,[expected+bytes([0,1,0])])
        self.assertEqual(reply(struct.pack("<I",5)),(1,()))
        self.assertEqual(reply(struct.pack("<I",5 | 1<<16)),(0,()))
        self.assertEqual(reply(struct.pack("<I",7)),(2,()))

    def test_native_hand_sequence_orders_commands_and_reverses_each_index(self):
        for op in (SUMMON,SET,LAY):
            with self.subTest(action=op):
                q = self.make()
                t = q.tell
                hand = t.field.pile(t.me,13)
                hand[:] = [Card(100),Card(101),Card(100)]
                t.slots = {(1,13,i):t.field.place(hand[j]) for i,j in enumerate((2,0,1))}
                q.ops = [op]*3
                q.now.semantic = [(11,op,code,(1,13,i)) for i,code in enumerate((100,100,101))]
                q.phases = lambda:{3:3}
                answer = q.idle()
                offset = 3 + IDLE.index(op)
                self.assertEqual([struct.unpack_from("<I3B",q.messages[-1],offset+i*7) for i in range(3)],
                                 [(100,0,2,0),(101,0,2,1),(100,0,2,2)])
                for i,row in enumerate((1,2,0)):
                    self.assertEqual(answer(struct.pack("<I",IDLE.index(op) | i<<16)),(row,()))
                with patch.object(t,"conversion_version",12):
                    self.assertEqual(q.idle()(struct.pack("<I",IDLE.index(op))),(0,()))
                with patch.dict(t.slots,{(1,13,0):t.slots[1,13,1]}):
                    self.assertEqual(q.by_location(op,q.commands(op)),q.commands(op))
                hand[0].code = 99
                self.assertEqual(q.by_location(op,q.commands(op)),q.commands(op))

    def test_normal_summons_scan_hand_before_field_and_turns_only_scan_field(self):
        q = self.make()
        t = q.tell
        for z in (3,1):
            t.slots[1,z,0] = t.field.put(Card(100+z),1,z,1)
        q.ops = [SUMMON]*3 + [TURN]*2
        q.now.semantic = [(11,op,code,(1,z,0)) for op,(code,z) in zip(
            q.ops,[(103,3),(101,1),(70368879,13),(103,3),(101,1)])]
        answer = q.idle()
        for op,expected in ((SUMMON,[2,1,0]),(TURN,[4,3])):
            self.assertEqual([answer(struct.pack("<I",IDLE.index(op) | i<<16))[0]
                              for i in range(len(expected))],expected)

    def test_steps_stay_with_each_effect_when_handlers_and_descriptions_reorder(self):
        q = self.make()
        opt = Step("option",1)
        q.lines = lambda i: [(9,(opt,)), (3,())] if i==0 else [(21,())]
        reply = q.idle()
        self.assertEqual(q.idle_effects(),[(1,21,()),(0,3,()),(0,9,(opt,))])
        self.assertEqual(reply(struct.pack("<I", 5 | 2<<16)),(0,(opt,)))
        self.assertEqual(reply(struct.pack("<I", 5 | 1<<16)),(0,()))

    def test_new_hand_entry_follows_existing_face_up_effect(self):
        q = self.make(False)
        self.assertEqual([i for i,_,_ in q.idle_effects()],[0,1])

    def test_preserve_md_bindings_when_source_order_is_unknown_or_legacy(self):
        for reason in ("shuffle","mismatch","unobserved","legacy","attached","other"):
            with self.subTest(reason=reason):
                q = self.make()
                if reason=="shuffle":
                    q.tell.HandShuffle(0,1,0,0,0)
                elif reason=="mismatch":
                    q.tell.field.on(1,12).code += 1
                elif reason=="unobserved":
                    q.tell.field.on(1,12).enabled_at = 0
                elif reason=="legacy":
                    q.tell.conversion_version = 1
                elif reason=="attached":
                    q.lines = lambda i:[(i,(Step("material_effect",i),))]
                else:
                    q.now.semantic[1] = (11,ACTIVATE,70368879,(0,13,0))
                self.assertEqual([i for i,_,_ in q.idle_effects()],[0,1])

    def test_same_name_draws_have_separate_orders_until_identity_is_lost(self):
        q = self.make()
        t = q.tell
        hand = t.field.pile(1,13)
        later = Card(hand[0].code)
        t.field.put(later,1,13,wire.CLOSED)
        t.slots[1,13,1] = t.field.place(later)
        q.ops.append(ACTIVATE)
        q.now.semantic.append((11,ACTIVATE,later.code,(1,13,1)))
        q.lines = lambda _: [(0,())]
        self.assertEqual([k for k,_,_ in q.idle_effects()],[1,0,2])
        t.HandShuffle(0,1,0,0,0)
        t.field.put(Card(later.code),1,13,wire.CLOSED)
        t.lie(1,13,[later.code]*3)
        self.assertEqual([k for k,_,_ in q.idle_effects()],[0,1,2])
        self.assertTrue(hand[2].enabled_at)
        t.field.enable(t.field.on(1,12))
        self.assertLess(hand[2].enabled_at,t.field.on(1,12).enabled_at)
        q.now.semantic[1]=(11,ACTIVATE,later.code,(1,13,2))
        q.ops.pop()
        self.assertEqual([k for k,_,_ in q.idle_effects()],[0,1])

    def test_anonymous_entries_do_not_acquire_an_order_when_later_named(self):
        q = self.make()
        t = q.tell
        t.field = Field(1)
        t.field.put(Card(),1,13,wire.CLOSED)
        t.field.put(Card(32353566),1,12,wire.OPEN)
        t.field.put(Card(),1,13,wire.CLOSED)
        t.lie(1,13,[70368879,70368879])
        self.assertTrue(all(not x.enabled_at for x in t.field.pile(1,13)))
        self.assertEqual([k for k,_,_ in q.idle_effects()],[0,1])

    def test_board_refresh_and_set_shuffle_cannot_preserve_an_old_timestamp(self):
        q = self.make()
        t = q.tell
        mid = next(m for m,c in self.cards.md.items() if c == 32353566)
        field = t.field.on(1,12)
        shown = dict(player=1,locate=12,index=0,card_id=mid,face_up=False)
        t.stands(1,12,shown,{})
        t.stands(1,12,dict(shown,face_up=True),{})
        self.assertFalse(field.enabled_at)
        t.field.enable(field)
        t.field.put(Card(field.code),1,8,wire.OPEN)
        t.board = dict(cards=[shown,dict(shown,locate=8)])
        t.MonstShuffle(0,1,1<<12|1<<8,0,0)
        self.assertFalse(field.enabled_at)
        self.assertFalse(t.field.on(1,8).enabled_at)

    def extra_summons(self,late=False):
        extra=[581014,1688285,3594985,3743515,7511613]
        t=Teller(self.cards,extra)
        t.me,t.out,t.facts=1,[],dict(resolving=None)
        t.rows=[] if late else [["DuelStart",0,0,0,0]]
        t.board=dict(counts=[[0]*18 for _ in range(2)],lp=[8000,8000],turn=0,turn_player=1,
                     cards=[dict(player=1,locate=14,index=i,card_id=mid)
                            for i,mid in enumerate((20577,9822,18313,21187,19504))])
        t.board["counts"][1][14]=5
        t.begin()
        t.slots={}
        t.lie(1,14,[7511613,581014,1688285,3743515,3594985],down=set(range(5)))
        t.slots[1,13,0]=t.field.put(Card(35844557),1,13,wire.CLOSED)
        q=Question.__new__(Question)
        q.tell,q.me,q.ops,q.messages=t,0,[SPECIAL]*6,[]
        q.now=Obj(semantic=[(11,SPECIAL,35844557,(1,13,0))]+
                            [(11,SPECIAL,c,(1,14,i)) for i,c in enumerate(
                                (7511613,581014,1688285,3743515,3594985))])
        q.phases=lambda: {3:6}
        return q

    def test_initial_extra_summons_precede_the_later_hand_procedure(self):
        q = self.extra_summons()
        answer = q.idle()
        packet, = q.messages
        self.assertEqual(packet[:4],bytes([11,0,0,6]))
        self.assertEqual([struct.unpack_from("<I3B",packet,4+7*i) for i in range(6)],
                         [(7511613,0,64,0),(3743515,0,64,1),(3594985,0,64,2),
                          (1688285,0,64,3),(581014,0,64,4),(35844557,0,2,0)])
        for i,expected in enumerate((1,4,5,3,2,0)):
            self.assertEqual(answer(struct.pack("<I",1 | i<<16)),(expected,()))

    def test_unverified_extra_origin_never_changes_the_command_index(self):
        for reason in ("late","shuffled","revealed","unidentified","unverified occupant","old"):
            q = self.extra_summons(late=reason=="late")
            t = q.tell
            if reason=="shuffled":
                t.shuffle_extra(1)
            if reason=="revealed":
                t.lie(1,14,[7511613,581014,1688285,3743515,3594985],down={1,2,3,4})
                self.assertFalse(t.field.pile(1,14)[0].enabled_at)
            if reason=="unidentified":
                t.slots.pop((1,14,1))
            if reason=="unverified occupant":
                t.field.pile(1,14)[-1].code = 0
            if reason=="old":
                t.conversion_version=1
            with self.subTest(reason=reason):
                self.assertEqual(q.idle()(struct.pack("<I",1)),(0,()))

    def test_record_version_cannot_change_inside_a_duel(self):
        with tempfile.TemporaryDirectory() as root:
            saved = record.Record(root, 1, "test")
            saved(over=None)
            head = next(record.checked_lines(saved.path,[]))
            self.assertEqual(head["conversion_version"],wire.CONVERSION_VERSION)
            for v in (True,0,-1,wire.CONVERSION_VERSION+1,"2",None):
                with patch.object(record,"lines",return_value=iter([dict(head,conversion_version=v)])):
                    with self.assertRaises(catalog.CatalogError):
                        list(record.checked_lines(saved.path,[]))
            with patch.object(record,"lines",return_value=iter([dict(head,conversion_version=2)])):
                self.assertEqual(next(record.checked_lines(saved.path,[]))["conversion_version"],2)
            with patch.object(record,"lines",return_value=iter([head,{"conversion_version":1}])):
                with self.assertRaises(catalog.CatalogError):
                    list(record.checked_lines(saved.path,[]))
            del head["conversion_version"]
            with patch.object(record,"lines",return_value=iter([head,{"deck":{"main":[],"extra":[]}}])), patch.object(record,"Seat") as factory:
                record.check(saved.path,self.cards)
                self.assertEqual(factory.return_value.teller.conversion_version,1)
