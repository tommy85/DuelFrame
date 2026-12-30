"""A face-up Extra Deck copy keeps its own identity across promotion."""
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

from duelframe import Cards
from duelframe.room import wire
from duelframe.room.field import Card, Field
from duelframe.room.seat import PublicMove, Standing
from duelframe.room.tell import Teller
from duelframe.shadow import piles
from duelframe.shadow.engine import EXTRA, GRAVE, HAND, NOWHERE, Public, Seat
from duelframe.shadow.shadow import Shadow


def slot(z,i=0,up=True):
    return 1 | z<<1 | i<<6 | int(up)<<14


class PublicCopies(unittest.TestCase):
    def test_overlay_and_summon_use_the_same_hidden_host(self):
        for me in (0,1):
            for first in (0,1):
                with self.subTest(me=me,first=first):
                    t = Teller(SimpleNamespace(md={7:70,8:80},art={},stats={}))
                    t.me,t.field,t.out,t.slots = me,Field(first),[],{}
                    p = 1-me
                    side = p ^ first
                    pile = t.field.pile(p,EXTRA)
                    closed = Card(0,8)
                    open_copy = Card(70,wire.OPEN,extra_stay=33)
                    pile.extend([closed,Card(0,8),open_copy])
                    material = Card(80,1)
                    t.field.zones[side,wire.MZONE,2] = material
                    t.rows = [["CardMove",0,16388+p,16448+p,8],
                              ["CardMove",3<<16,28+p,16384+p,7]]
                    for k,row in enumerate(t.rows):
                        t.skip = k+1
                        t.CardMove(k,*row[1:])
                    self.assertEqual(t.out[0][9:13],bytes([side,wire.EXTRA|wire.OVERLAY,0,0]))
                    self.assertEqual(t.out[1][5:9],bytes([side,wire.EXTRA,0,8]))
                    self.assertIs(t.field.on(p,0),closed)
                    self.assertEqual(closed.under,[material])
                    self.assertEqual(open_copy.under,[])
                    self.assertIs(t.extra_copy(p,EXTRA,1,70,33),open_copy)

    def test_a_closed_departure_cannot_consume_a_face_up_namesake(self):
        for me in (0,1):
            for first in (0,1):
                p = 1-me
                t = Teller(SimpleNamespace(md={7:70,8:80},art={},stats={}))
                t.me,t.field,t.out,t.slots = me,Field(first),[],{}
                pile = t.field.pile(p,EXTRA)
                concealed,another = Card(0,8),Card(0,8)
                older,public = Card(80,wire.OPEN,extra_stay=4),Card(70,wire.OPEN,extra_stay=5)
                pile.extend([concealed,another,older,public])
                t.rows = [["CardMove",3<<16,p|28,p|16384,7]]
                t.CardMove(0,*t.rows[0][1:])
                self.assertIs(t.field.on(p,0),concealed)
                self.assertEqual(t.out[-1][5:9],bytes([p^first,wire.EXTRA,0,8]))
                self.assertEqual(pile,[another,older,public])
                self.assertEqual(public.extra_stay,5)
                self.assertIs(t.leaving(p|28|64|16384,80,extra=4),older)
                self.assertIs(t.leaving(p|28|128|16384,70,extra=5),public)

    def test_a_face_up_arrival_is_never_a_spare_hidden_slot(self):
        t = Teller(SimpleNamespace(md={7:70},art={},stats={}))
        t.me,t.field = 0,Field(0)
        pile = t.field.pile(1,EXTRA)
        known = Card(70,wire.OPEN,extra_stay=3)
        pile.append(known)
        for blocked in (Card(0,8,status=8),Card(0,8,extra_stay=4),Card(0,8,arrival=3),Card(99,8)):
            pile.insert(0,blocked)
            with self.assertRaises(ValueError):
                t.leaving(29,70)
            self.assertEqual(pile,[blocked,known])
            pile.pop(0)
        held = Card(0,8)
        pile.insert(0,held)
        t.field.extra_shown[1][0] = held
        with self.assertRaises(ValueError):
            t.leaving(29,70)
        self.assertIs(t.leaving(29|64|16384,70,extra=3),known)
        known.extra_stay = 0
        t.field.extra_shown[1].clear()
        self.assertIs(t.leaving(29,70),held)

    def test_an_earlier_closed_namesake_is_not_a_selection_receipt(self):
        t = Teller(SimpleNamespace(md={7:70},art={},stats={}))
        t.me,t.field = 0,Field(0)
        a,b = Card(70,8),Card(70,8,status=8)
        public = Card(70,wire.OPEN,extra_stay=7)
        pile = t.field.pile(1,EXTRA)
        pile.extend([a,b,public])
        t.extra_choice = a
        with self.assertRaises(ValueError):
            t.leaving(29,70)
        t.resolving = t.applied_link = 1
        t.running_link = (0,8,33)
        t.extra_group = 1,1,[(0,1,b,70)]
        t.field.extra_shown[1][0] = b
        self.assertIs(t.leaving(29,70),b)
        t.extra_group = 1,1,[(0,1,b,70),(1,0,a,70)]
        t.field.extra_shown[1][1] = a
        t.extra_choice = b
        self.assertIs(t.leaving(29,70),b)
        t.extra_choice = None
        with self.assertRaises(ValueError):
            t.leaving(29,70)
        self.assertEqual(pile,[a,b,public])

    def test_the_confirmed_second_copy_survives_only_its_consecutive_materials(self):
        for public in (True,False):
            for interrupted in ("other","prior",None):
                t = Teller(SimpleNamespace(md={7:70,8:80,9:90},art={},stats={}))
                t.me,t.field,t.out,t.slots = 0,Field(0),[],{}
                a,b = Card(70,8),Card(70,8,status=8)
                pile = t.field.pile(1,EXTRA)
                pile.extend([a,b])
                if public:
                    pile.append(Card(70,wire.OPEN,extra_stay=7))
                t.resolving = t.applied_link = 1
                t.running_link = (0,8,33)
                t.extra_group = 1,1,[(0,0,a,70),(1,1,b,70)]
                t.field.extra_shown[1].update({0:a,1:b})
                t.extra_choice = b
                t.field.zones[0,wire.MZONE,1] = x = Card(80,1)
                t.field.zones[0,wire.MZONE,2] = y = Card(90,1)
                t.rows = [["CardMove",0,16386,16448,8],
                          ["CardMove",0,16388,16512,9],
                          ["CardMove",3<<16,29,16384,7]]
                if interrupted == "other":
                    t.rows[1][3] += 2
                if interrupted == "prior":
                    previous = Card(90,wire.OPEN)
                    x.under.append(previous)
                    t.rows[1] = ["CardMove",0,16450,16416,9]
                t.skip = 1
                if interrupted:
                    prior = list(pile)
                    with self.assertRaisesRegex(ValueError,"interrupted attachment"):
                        t.CardMove(0,*t.rows[0][1:])
                    self.assertEqual(pile,prior)
                    self.assertEqual((a.under,b.under,t.out),([],[],[]))
                    self.assertIs(t.field.on(0,1),x)
                    self.assertIs(t.field.on(0,2),y)
                    if interrupted == "prior":
                        self.assertEqual(x.under,[previous])
                        self.assertFalse(t.field.pile(0,GRAVE))
                    continue
                t.CardMove(0,*t.rows[0][1:])
                self.assertIs(t.extra_choice,b)
                self.assertEqual(b.under,[x])
                for i in (1,2):
                    t.skip = i+1
                    t.CardMove(i,*t.rows[i][1:])
                self.assertIs(t.field.on(0,0),b)
                self.assertEqual(b.under,[x,y])
                self.assertEqual(a.under,[])
                self.assertEqual([m[11] for m in t.out[:2]],[1,1])
                self.assertEqual(t.out[2][7],1)
                self.assertIsNone(t.extra_group)
                self.assertIsNone(t.extra_choice)

    def test_other_player_picks_a_disclosed_face_up_copy_from_my_pile(self):
        receipt = (4,1,EXTRA,77)
        s = SimpleNamespace(him=0, me=1, next=0, cursor=6, asked=[dict(end=8)],
            waiting=("RunList",0,7,0,0),
            want=[None]*6+[["CardLockon",1,EXTRA,2,77],["CardMove",0,slot(EXTRA,2),35,77]],
            arrivals=SimpleNamespace(by_row={6:receipt,7:receipt}),
            public=SimpleNamespace(shown={EXTRA:({}, {})}),
            seat=SimpleNamespace(stays={11:receipt,13:(5,1,EXTRA,77)}),
            e=lambda fn,p,z,i:int(i>0), pile=lambda p,z:[9,11,13], card=lambda uid:77)
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        rows = [[77,13,EXTRA],[77,11,EXTRA],[77,9,EXTRA]]
        pick = lambda: piles.selection(s,rows,1,1,True,[])
        self.assertEqual(pick(),[1])
        self.assertEqual(piles.selection(s,rows[1:]+rows[:1],1,1,True,[]),[0])
        self.assertFalse(piles.selection(s,rows,1,1,False,[]))
        self.assertFalse(piles.selection(s,rows+rows[:1],1,1,True,[]))
        self.assertFalse(piles.selection(s,[[91,9,EXTRA],*rows[:2]],1,1,True,[]))
        for destination in (s.want[7][2],slot(EXTRA,1),slot(EXTRA,0,False)):
            s.want[7][3] = destination
            self.assertIsNone(pick())
        s.want[7][3] = 35
        s.asked[0]["end"] = 7
        self.assertIsNone(pick())
        s.asked[0]["end"] = 8
        s.arrivals.by_row[7] = (5,1,EXTRA,77)
        self.assertIsNone(pick())
        del s.arrivals.by_row[7]
        self.assertIsNone(pick())
        s.arrivals.by_row[7] = receipt
        s.e = lambda *args:0
        self.assertIsNone(pick())

    def test_disclosure_names_the_public_arrival_without_disclosing_a_handle(self):
        for chosen, stamp in ((51,1),(53,2),(55,None)):
            e = Mock(return_value=3)
            e.card.return_value = 77
            public = Public(e)
            seat = Seat(e,public,0,"test")
            for uid,i in ((51,1),(53,2)):
                seat.event("CardMove",uid,slot(i),slot(EXTRA,i),0)
            public.tell("CardLockon",1,EXTRA,2)
            public.tell("RunDialog",2,590,chosen|1<<16)
            seat.event("RunDialog",2,590,chosen|1<<16,0)
            self.assertEqual(seat.log[-1],["CardLockon",1,EXTRA,2,77])
            self.assertEqual(seat.pile_refs,[[2,stamp]] if stamp else [])

    def test_visible_reveal_ordinal_is_never_the_extra_slot(self):
        data = SimpleNamespace(md={7:70},art={},stats={70:(0x1000021,1,1,4,500,400)})
        lock = ["CardLockon",1,EXTRA,2,7]
        rows = [["DuelStart",0,0,0,0],["CardMove",0,slot(0),slot(EXTRA,1),7],
                ["CardMove",0,slot(1),slot(EXTRA,2),7],lock]
        for stamp in (2,3):
            state = Standing(Cards.load())
            state.hear(dict(log=rows,log_at=0,pile_refs=[[3,stamp]]))
            t = Teller(data)
            t.me,t.field,t.out = 0,Field(0),[]
            t.rows = state.convert.log
            pile = t.field.pile(1,EXTRA)
            pile.extend([Card(),Card(70,wire.OPEN,extra_stay=2),Card(70,wire.OPEN,extra_stay=3)])
            t.CardLockon(3,*lock[1:])
            self.assertIs(t.field.extra_shown[1][0],pile[stamp-1])
            self.assertEqual(t.out,[wire.say(wire.CONFIRM_CARDS,"3BI3B",0,0,1,70,1,wire.EXTRA,stamp-1)])
            self.assertEqual(pile[0].code,0)
            self.assertEqual(state.arrivals.faceup_extra,{2:(1,EXTRA,7),3:(1,EXTRA,7)})
            with self.assertRaises(ValueError):
                t.field.confirm_extra(1,[(0,70)],origins={0:5-stamp})
            with self.assertRaises(ValueError):
                t.field.confirm_extra(1,[(1,70)],origins={1:stamp})
            self.assertEqual(t.field.extra_shown[1],{0:pile[stamp-1]})
        for bad in (["CardLockon",0,EXTRA,2,7],["CardLockon",1,GRAVE,2,7],
                    ["CardLockon",1,EXTRA,2,0],["CardLockon",1,EXTRA,2,8]):
            with self.assertRaises(ValueError):
                piles.Arrivals().read(0,[*rows[:-1],bad],[[3,2]])
        move = ["CardMove",0,slot(EXTRA,1),slot(HAND,up=False),7]
        with self.assertRaises(ValueError):
            piles.Arrivals().read(0,[*rows[:-1],move,lock],[[3,2],[4,2]])

    def test_disclosed_extra_choice_needs_the_receipt_in_the_current_interval(self):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,0,5
        s.asked = [dict(end=6)]
        s.want = [None]*5+[["CardLockon",1,EXTRA,2,77]]
        s.public = SimpleNamespace(shown={EXTRA: ({},{})})
        s.seat = SimpleNamespace(stays={11:(2,1,EXTRA,77),13:(3,1,EXTRA,77)})
        s.e = lambda fn,p,z,i:int(i>0)
        s.pile = lambda p,z:[9,11,13]
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        s.card = lambda uid:77
        choices = [[77,13,EXTRA],[77,11,EXTRA]]
        for stamp,row in ((2,1),(3,0)):
            s.arrivals = SimpleNamespace(by_row={5:(stamp,1,EXTRA,77)})
            for kind in (6,11):
                s.waiting = ("RunList",1,kind,0,1)
                self.assertEqual(piles.selection(s,choices,1,1,False,[]),[row])
                self.assertFalse(piles.selection(s,choices,0,1,False,[]))
                self.assertFalse(piles.selection(s,choices+choices,1,1,False,[]))
                self.assertFalse(piles.selection(s,choices,1,1,True,[0]))
            s.waiting = ("RunList",1,39,0,1)
            self.assertFalse(piles.selection(s,choices,1,1,False,[]))
        s.waiting = ("RunList",1,6,0,1)
        shown = s.public.shown[EXTRA][1]
        shown[11] = 0
        self.assertFalse(piles.selection(s,choices,1,1,False,[]))
        shown[13] = 1
        self.assertFalse(piles.selection(s,choices,1,1,False,[]))
        s.want[5][2] = 1<<8 | EXTRA
        self.assertEqual(piles.selection(s,choices,1,1,False,[]),[0])
        del shown[13]
        self.assertEqual(piles.selection(s,choices,1,1,False,[]),[0])
        shown.clear()
        self.assertFalse(piles.selection(s,choices,1,1,False,[]))
        s.want[5][2] = EXTRA
        s.asked[0]["end"] = 5
        self.assertFalse(piles.selection(s,choices,1,1,False,[]))
        s.asked[0]["end"] = 7
        s.want.append(["CardLockon",1,EXTRA|1<<8,2,77])
        s.arrivals.by_row[6] = (2,1,EXTRA,77)
        self.assertFalse(piles.selection(s,choices,1,1,False,[]))

    def test_whole_inspection_never_reinterprets_an_ordinal_as_a_physical_slot(self):
        data = SimpleNamespace(md={7:70}, art={}, stats={70:(0x1000021,)})
        for stamp in (2,3):
            t = Teller(data)
            t.me,t.field,t.out = 0,Field(0),[]
            t.resolving = t.applied_link = 1
            t.inspection = lambda p: "immediate"
            t.extra_display = 1,1,(66,70,70)
            t.pending_shuffle = 1,1
            pile = t.field.pile(1,EXTRA)
            pile.extend([Card(66),Card(70,wire.OPEN,extra_stay=2),Card(70,wire.OPEN,extra_stay=3)])
            show = PublicMove(["CardLockon",1,EXTRA,2,7])
            show.extra_entry = stamp
            move = PublicMove(["CardMove",0,slot(EXTRA,stamp-1),slot(HAND,up=False),7])
            move.extra_entry = stamp
            t.rows = [show,move]
            t.CardLockon(0,*show[1:])
            self.assertFalse(t.out)
            self.assertIs(t.field.extra_shown[1][0],pile[stamp-1])
            move.extra_entry = 5-stamp
            t.CardLockon(0,*show[1:])
            self.assertEqual(t.out,[wire.say(wire.CONFIRM_CARDS,"3BI3B",0,0,1,70,1,wire.EXTRA,stamp-1)])
            show.extra_entry = 5-stamp
            with self.assertRaisesRegex(ValueError,"conflicting"):
                t.CardLockon(0,*show[1:])
            self.assertIs(t.field.extra_shown[1][0],pile[stamp-1])
            show[2] = 3<<8|EXTRA
            with self.assertRaisesRegex(ValueError,"invalid"):
                t.CardLockon(0,*show[1:])
            self.assertEqual(len(t.out),1)

    def test_only_a_public_entrance_can_bind_a_card_and_a_new_move_resets_it(self):
        public = SimpleNamespace(told=[],locked=[])
        e = Mock(return_value=1)
        e.card.return_value = 77
        s = Seat(e,public,0,"test")
        s.event("CardMove",51,slot(0),slot(EXTRA,2),0)
        s.event("CardMove",53,slot(1),slot(EXTRA,3),0)
        s.event("CardMove",55,slot(2),slot(GRAVE),0)
        self.assertEqual(s.stays,{51:(1,1,EXTRA,77),53:(2,1,EXTRA,77),55:(1,1,GRAVE,77)})
        self.assertEqual(s.pile_entry,{55:1})
        public.locked.append(dict(uid=51,slot=(1,EXTRA,3)))
        s.event("CardLockon",1,3<<8|EXTRA,0,0)
        s.event("CardHappen",slot(EXTRA,3),77,12<<16|51,0)
        s.event("CardMove",51,slot(EXTRA,3),slot(HAND,up=False),0)
        s.event("CardMove",51,slot(HAND,up=False),slot(EXTRA,3),0)
        s.event("CardMove",51,slot(EXTRA,3),slot(GRAVE,1),0)
        self.assertEqual(s.pile_refs,[[3,1],[4,1],[5,1],[7,7]])
        self.assertEqual(s.pile_entry,{55:1,51:2})
        self.assertEqual(s.stays[51],(2,1,GRAVE,77))
        self.assertEqual(s.stays[53],(2,1,EXTRA,77))
        self.assertNotIn(51,{x for row in s.log for x in row[1:]})
        # An Extra Deck inspection has no entrance. Even a card
        # publicly shown as it leaves does not acquire a prior slot.
        s.event("CardMove",59,slot(EXTRA,1,False),slot(GRAVE,2),0)
        s.event("CardMove",61,slot(EXTRA,1),slot(GRAVE,3),0)
        self.assertEqual(len(s.pile_refs),4)

    def test_two_simultaneous_stays_can_share_a_serial_without_sharing_a_zone(self):
        state = Standing(Cards.load())
        add = ["CardMove",0,slot(1),slot(EXTRA,3),77]
        move = ["CardMove",0,slot(EXTRA,3),slot(GRAVE),77]
        rows = [add,move,["CardHappen",slot(GRAVE),77,11<<16,77]]
        state.hear(dict(log=rows,log_at=0,pile_refs=[[1,1],[2,1]]))
        first,second,third = state.convert.log
        self.assertEqual((first.extra_arrival,second.extra_entry,second.arrival,third.source_entry),(1,1,1,1))
        self.assertEqual((first.arrival,second.entry,third.extra_entry),(0,0,0))
        self.assertFalse(state.arrivals.faceup_extra)
        self.assertEqual(state.arrivals.visible,{1:(1,GRAVE,77)})

    def test_only_this_open_copy_may_supply_the_activation_or_departure(self):
        a = ["CardMove",0,slot(0),slot(EXTRA,2),77]
        b = ["CardMove",0,slot(1),slot(EXTRA,3),77]
        off = ["CardMove",0,slot(EXTRA,3),slot(HAND,up=False),77]
        state = Standing(Cards.load())
        state.hear(dict(log=[["DuelStart",0,0,0,0],a,b],log_at=0))
        for bad in (["CardMove",0,slot(EXTRA,3,False),slot(0),77],
                    ["CardMove",0,slot(EXTRA,3)^1,slot(0),77],
                    ["CardHappen",slot(EXTRA,3),88,11<<16,88]):
            with self.assertRaises(ValueError):
                state.hear(dict(log_at=3,log=[bad],pile_refs=[[3,2]]))
        receipt = dict(log_at=3,log=[off],pile_refs=[[3,2]])
        state.hear(receipt)
        state.hear(receipt)
        with self.assertRaises(ValueError):
            state.hear(dict(receipt,pile_refs=[[3,3]]))
        with self.assertRaises(ValueError):
            state.hear(dict(log_at=4,log=[off],pile_refs=[[4,2]]))
        self.assertEqual(state.arrivals.faceup_extra,{3:(1,EXTRA,77)})

    def test_the_promoted_copy_is_used_also_after_the_last_prompt(self):
        data = SimpleNamespace(md={7:70},art={},stats={70:(0x1000021,1,1,4,500,400)})
        t = Teller(data)
        t.me,t.field,t.facts,t.board,t.slots,t.out,t.moved = 0,Field(0),dict(pile_names=[]),dict(cards=[]),{},[],[]
        hidden = Card(70,8)
        a,b = Card(70,wire.OPEN,status=8,extra_stay=2),Card(70,wire.OPEN,extra_stay=3)
        pile = t.field.pile(1,EXTRA)
        pile.extend([hidden,a,b])
        state = Standing(Cards.load())
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],
               ["CardMove",0,slot(0),slot(EXTRA,1),7],["CardMove",0,slot(1),slot(EXTRA,2),7]]))
        lock = ["CardLockon",1,2<<8|EXTRA,0,0]
        move = ["CardMove",0,slot(EXTRA,2),slot(HAND,up=False),7]
        state.hear(dict(log_at=3,log=[lock,move],pile_refs=[[3,2],[4,2]]))
        t.rows = state.convert.log
        t.CardLockon(3,*lock[1:])
        self.assertEqual(t.out,[wire.say(wire.BECOME_TARGET,"5B",1,1,wire.EXTRA,1,wire.OPEN)])
        t.lie(1,EXTRA,[0,70,70],{0})
        t.pile_identities()
        self.assertEqual([t.slots[1,EXTRA,i][2] for i in range(3)],[0,2,1])
        self.assertEqual(t.observed_order(1,EXTRA),[hidden,b,a])
        self.assertEqual(pile,[hidden,a,b])
        t.skip = 5
        t.CardMove(4,*move[1:])
        self.assertIs(t.field.pile(1,HAND)[0],a)
        self.assertFalse(a.extra_stay)
        self.assertEqual(pile,[hidden,b])
        self.assertEqual(t.out[-1][1:9],bytes([0,0,0,0,1,wire.EXTRA,1,wire.OPEN]))
        with self.assertRaises(ValueError):
            t.extra_copy(1,EXTRA,1,70,2)
        with self.assertRaises(ValueError):
            t.extra_copy(1,EXTRA,0,70,3)

    def test_shadow_uses_the_observed_entrance_even_when_both_printings_are_identical(self):
        s = Shadow.__new__(Shadow)
        s.me,s.him,s.next,s.cursor = 0,1,0,5
        s.asked = [dict(end=6)]
        row = ["CardMove",0,slot(EXTRA,2),slot(HAND,up=False),77]
        s.want = [None]*5+[row]
        s.arrivals = SimpleNamespace(by_row={5:(2,1,EXTRA,77)})
        s.seat = SimpleNamespace(stays={11:(2,1,EXTRA,77),13:(3,1,EXTRA,77)})
        s.e = lambda fn,p,z,i:int(i>0)
        s.pile = lambda p,z:[9,11,13]
        s.uid = lambda p,z,i:s.pile(p,z)[i]
        s.card = lambda uid:77
        choices = [[77,13,EXTRA],[77,11,EXTRA]]
        self.assertEqual(piles.selection(s,choices,1,1,True,[]),[1])
        s.want[5] = ["CardMove",3<<16,slot(EXTRA,2),slot(2),77]
        self.assertEqual(s.extra_summon(s.want[5],choices),1)
        self.assertIsNone(s.extra_summon(s.want[5],choices[:1]))
        self.assertIsNone(s.extra_summon(s.want[5],choices+[[77,11,GRAVE]]))
        s.asked[0]["end"] = 5
        self.assertIsNone(piles.extra_source(s,5))
        self.assertIsNone(s.extra_summon(s.want[5],choices))
        s.asked[0]["end"] = 6
        s.e = lambda fn,p,z,i:int(i==2)
        self.assertIsNone(piles.extra_source(s,5))
        self.assertIsNone(s.extra_summon(s.want[5],choices))
        self.assertFalse(piles.selection(s,choices,1,1,True,[]))
        s.waiting = ("WaitInput",4,0,2,1)
        s.items = lambda:[[77,13,EXTRA,11<<16|77]]
        s.want[5] = ["CardHappen",slot(EXTRA,2),77,12<<16,77]
        self.assertIsNone(s.offered(((1,EXTRA,2),(3,),77,0)))
        self.assertIsNone(piles.extra_trigger(s,5,s.items()))
        s.e = lambda fn,p,z,i:int(i>0)
        self.assertIsNone(s.offered(((1,EXTRA,2),(3,),77,0)))
        self.assertIsNone(piles.extra_trigger(s,5,s.items()))
        rows = [*s.items(),[77,11,EXTRA,10<<16|77],[77,11,EXTRA,11<<16|77]]
        self.assertEqual(piles.extra_trigger(s,5,rows),2)
        self.assertIsNone(piles.extra_trigger(s,5,rows+rows))
        self.assertIsNone(piles.extra_trigger(s,5,rows+[[77,11,GRAVE,11<<16|77]]))
        for phase in (4,5):
            s.waiting = ("WaitInput",phase,0,2,1)
            act = (1,EXTRA,2),(3,),77,0
            s.items = lambda:rows
            self.assertEqual(s.offered(act),[("DuelComDoCommand",1,NOWHERE,2,3)])
            for conflicts in ([[77,11,EXTRA,11<<16|88]],[[77,11,EXTRA,0]],
                              rows+[[77,11,GRAVE,11<<16|77]],rows+rows):
                s.items = lambda:conflicts
                self.assertIsNone(s.offered(act))
        s.arrivals.by_row[5] = (3,1,EXTRA,77)
        for wrong in (["CardMove",0,slot(EXTRA,1),slot(HAND,up=False),77],
                      ["CardHappen",slot(EXTRA,1),77,12<<16,77],
                      ["CardLockon",1,EXTRA | 1<<8,0,0],
                      ["CardLockon",1,EXTRA | 3<<8,0,0],
                      ["CardLockon",1,EXTRA,0,0]):
            s.want[5] = wrong
            self.assertIsNone(piles.extra_source(s,5))
            self.assertFalse(piles.selection(s,choices,1,1,True,[]))
        s.want[5] = ["CardLockon",1,EXTRA | 2<<8,0,0]
        self.assertEqual(piles.selection(s,choices,1,1,True,[]),[0])
        self.assertFalse(piles.selection(s,choices+[[77,13,GRAVE]],1,1,True,[]))

    def test_one_batch_cannot_target_the_same_extra_copy_twice(self):
        t = Teller(SimpleNamespace(md={7:70},art={},stats={}))
        t.me,t.field,t.out,t.board,t.facts = 0,Field(0),[],dict(cards=[]),{}
        t.field.pile(1,EXTRA).append(Card(70,wire.OPEN,extra_stay=2))
        state = Standing(Cards.load())
        lock = ["CardLockon",1,EXTRA,0,0]
        state.hear(dict(log_at=0,log=[["DuelStart",0,0,0,0],["CardMove",0,slot(1),slot(EXTRA),7],lock,lock],
                        pile_refs=[[2,2],[3,2]]))
        t.rows = state.convert.log
        with self.assertRaisesRegex(ValueError,"repeated"):
            t.CardLockon(2,*lock[1:])
        self.assertEqual(t.out,[])
        t.rows = t.rows[:3]
        t.CardLockon(2,*lock[1:])
        t.CardLockon(2,*lock[1:])
        self.assertEqual(len(t.out),2)
