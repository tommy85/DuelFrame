"""Disclosures that bind an earlier action without another choice."""
import collections
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from duelframe.shadow import pending
from duelframe.shadow.base import DECK, EXTRA, GRAVE, HAND, LOW, MONSTER
from duelframe.shadow.ledger import Ledger
from duelframe.shadow.shadow import Shadow


class PublicExits(unittest.TestCase):
    def setUp(self):
        s = self.s = Shadow.__new__(Shadow)
        s.cursor, s.next, s.me, s.him = 0, 0, 0, 1
        s.stats = collections.Counter()
        s.excluded = set()
        s.e = Mock(return_value=2)
        s.uid, s.name = Mock(return_value=7), Mock()
        s.card, s.loose = Mock(return_value=11), Mock(return_value=True)
        s.public = SimpleNamespace(shown={DECK: ({}, {})})
        self.hand = 1 | HAND << 1 | 2 << 6
        self.grave = 1 | GRAVE << 1 | 2 << 6 | 1 << 14
        s.asked = [dict(end=2)]
        s.want = [["CardMove", 9 << 16, 1 | DECK << 1, self.hand, 0],
                  ["CardHappen", self.hand, 77, 0, 77]]

    def test_an_immediate_disclosure_precedes_the_draw_trigger(self):
        s = self.s
        s.disclose_draw()
        s.uid.assert_called_once_with(1, DECK, 0)
        s.name.assert_called_once_with(7, 77)

    def test_no_private_or_ambiguous_draw_is_named(self):
        s = self.s
        for change in ("not known yet", "old hand card", "other slot", "other player", "copied", "separate event", "already shown", "reserved"):
            with self.subTest(change=change):
                s.asked = [dict(end=1 if change == "not known yet" else 2)]
                draw, trigger = [list(x) for x in s.want]
                if change == "old hand card":
                    draw[3] = trigger[1] = self.hand - 64
                if change == "other slot":
                    trigger[1] -= 64
                if change == "other player":
                    draw[2] ^= 1
                if change == "copied":
                    trigger[2] += 1
                if change == "separate event":
                    trigger[3] = 1 << 16
                original = s.want
                s.want = [draw, trigger]
                s.public.shown[DECK][1].clear()
                if change == "already shown":
                    s.public.shown[DECK][1][7] = 0
                s.loose.return_value = change != "reserved"
                s.disclose_draw()
                s.name.assert_not_called()
                s.want = original

    def shuffled_draw(self):
        s = self.s
        hand = [3,5,7]
        s.cursor, s.next = 2, 0
        s.uids = [7,0,0]
        s.want = [s.want[0],["HandShuffle",1,0,0,0],["CardHappen",self.hand-64,77,0,77]]
        ask = ["RunDialog",4,1,1]
        board = dict(my_player=0,turn_player=1,turn=7,phase=0,counts=[[],[0]*HAND+[3]])
        facts = dict(ask=ask,hand=[[1,77]],chain=[],locked=[],activating=None,resolving=None,
                     happened=[dict(turn=7,player=1,zone=HAND,card=77,effect=0)])
        frame = dict(board=board,window="RunDialog",subtype=4)
        s.asked = [dict(ask=ask,end=3,said=[dict(frame=frame,facts=facts)])]
        s.waiting = ("RunDialog",3,1,7,1)
        s.e.side_effect = lambda fn,*args: {"DuelWhichTurnNow":1,"DuelGetTurnNum":7}.get(fn,0)
        s.e.dialog.return_value = dict(mix=[[1,371],[5,77],[5,77]])
        s.public = SimpleNamespace(chain=[],activating=None,resolving=None)
        s.card = {3:19,5:77,7:77}.get
        s.pile = lambda p,z: hand[:]
        s.whose = lambda n: 7
        book = s.book = Ledger(lambda *args: True)
        a,b,c = (book.new(r) for r in (None,None,0))
        book.name[b] = 77
        s.here = {book.of[a]:3,book.of[b]:5}
        stays = book.mix(1,[a,b,c],[0,77,0])
        book.about = [c,0,stays[1]]
        def exchange(p,z,i,j):
            self.assertEqual((p,z),(1,HAND))
            hand[i],hand[j] = hand[j],hand[i]
        s.exchange = exchange
        return hand, facts

    def shuffled_discards(self):
        s = self.s
        s.cursor,s.next = 1,0
        s.want = [["HandShuffle",1,0,0,0],["PhaseChange",1,5,0,0],
                  ["CardMove",10<<16,27,16417,21],["CardMove",10<<16,27,16481,77],
                  ["TurnChange",0,0,0,0],["PhaseChange",0,0,0,0]]
        counts = [[0]*18,[0]*18]
        counts[1][HAND] = counts[1][GRAVE] = 2
        cards = [dict(player=1,locate=GRAVE,index=i,card_id=c,face_up=True) for i,c in enumerate((21,77))]
        board = dict(my_player=0,counts=counts,cards=cards)
        facts = dict(hand=[[0,77]])
        q = dict(end=6,said=[dict(frame=dict(board=board),facts=facts)])
        s.asked = [q]
        s.e.side_effect = lambda op,p,i:int(op=="DuelGetHandCardOpen" and i==1)
        names = {3:21,5:77,7:77,9:22}
        s.real = s.card = names.get
        book = s.book = Ledger(lambda *args:True)
        start = [book.new(None) for _ in names]
        for u,t in zip(names,start):
            book.learn(t,names[u])
        stays = book.mix(0,start)
        book.about = [0,0,*stays[:2],0,0]
        return list(names),stays,q,board,facts

    def test_same_slot_can_discard_twice_before_the_next_visible_hand(self):
        hand,stays,*_ = self.shuffled_discards()
        want = hand[:]
        for _ in range(2):
            self.s.hand_disclosures(0,1,hand,want)
            self.assertEqual(want,[3,7,5,9])
            self.assertEqual([self.s.book.of[x] for x in stays],[1,3,2,4])
        self.assertEqual(self.s.stats["hand copies identified by discards"],1)

    def test_later_hand_requires_matching_exits_and_surviving_positions(self):
        for issue in ("again","unrelated","index","serial","concealed","unseen","size","arrival","name","duplicate",
                      "out of order","grave size"):
            with self.subTest(issue=issue):
                hand,stays,q,board,facts = self.shuffled_discards()
                s = self.s
                if issue == "again": s.want[1] = s.want[0]
                if issue == "unrelated": s.want[2][1] = 0
                if issue == "index": s.want[3][2] += 64
                if issue == "serial": s.book.about[3] = stays[2]
                if issue == "concealed": board["cards"][1]["face_up"] = False
                if issue == "unseen": facts["hand"] = []
                if issue == "size": board["counts"][1][HAND] = 3
                if issue == "grave size": board["counts"][1][GRAVE] = 0
                if issue == "out of order":
                    s.want[2][3],s.want[3][3] = s.want[3][3],s.want[2][3]
                    board["cards"][0]["index"],board["cards"][1]["index"] = 1,0
                if issue == "arrival": board["cards"][1]["card_id"] = 88
                if issue == "name": facts["hand"][0][1] = 88
                if issue == "duplicate": facts["hand"] *= 2
                want = hand[:]
                s.hand_disclosures(0,1,hand,want)
                self.assertEqual(want,hand)
                self.assertEqual(s.book.swaps,0)

    def test_same_discard_slot_only_after_a_real_exit(self):
        s = self.s
        s.cursor,s.next = 2,0
        self.shuffled_discards()
        s.cursor = 2
        s.waiting = ("WaitInput",8,32,0,1)
        s.public = SimpleNamespace(chain=[],activating=None,said=None)
        s.stack,s.whose,s.shown = [],lambda n:0,{}
        s.chosen = lambda *a:[0]
        s.e.slots.return_value = [(1,HAND,0),(1,HAND,1)]
        s.e.side_effect = lambda op,*a: {"DuelComGetCommandMask":4096,"DuelGetCurrentPhase":5}.get(op,0)
        s.end_discard = Mock(return_value=True)
        call = [("DuelComDoCommand",1,HAND,0,12)]
        self.assertEqual(s.ways(),[call])
        s.stack.append(SimpleNamespace(cursor=2,why="WaitInput 8 32",ways=[call],n=1))
        self.assertNotIn(call,s.ways())
        s.cursor += 1
        self.assertEqual(s.ways(),[call])
        self.assertEqual(s.end_discard.call_count,2)

    def mixed_visible_draw(self):
        s = self.s
        s.cursor,s.next = 3,0
        s.want = [["CardMove",9<<16,1 | DECK<<1,1<<14 | 2<<6 | HAND<<1 | 1,0],
                  ["ChainEnd",257,13,1,88],["HandShuffle",1,0,0,0]]
        s.uids = [7,13,0]
        facts = dict(hand=[[0,77]],chain=[],locked=[],activating=None,resolving=None)
        s.asked = [dict(end=3,said=[dict(frame=dict(board=dict(my_player=0,counts=[[],[0]*HAND+[3]])),facts=facts)])]
        s.public = SimpleNamespace(chain=[],resolving=None,activating=None,locked=[])
        s.held,s.shown,s.excluded,s.stay = set(),{},{},{}
        s.e.side_effect = lambda op,p,k: 3 if op=="DuelGetCardNum" else int(k==1)
        s.uid = lambda p,z,i: [5,7,3][i]
        book = s.book = Ledger(lambda *args:True)
        a,b,c = book.new(None),book.new(None),book.new(0)
        s.here = {1:3,2:5,3:7}
        s.way = {3:1,5:2,7:3}.get
        book.mix(2,[a,b,c],[77,0,0])
        book.about = [c,0,0]
        names = {3:77,5:MONSTER,7:MONSTER}
        s.card,s.name = names.get,Mock(side_effect=names.__setitem__)
        return names

    def test_only_the_open_draw_keeps_the_disclosed_identity(self):
        names = self.mixed_visible_draw()
        s = self.s
        want = [3,5,7]
        for _ in range(2):
            s.hand_disclosures(0,1,[5,7,3],want)
        self.assertEqual(want,[7,5,3])
        self.assertEqual(names,{7:77,5:MONSTER,3:MONSTER})
        self.assertEqual(s.book.label(1),0)
        self.assertEqual(s.book.label(3),77)
        self.assertEqual(s.book.swaps,1)
        self.assertEqual(s.stats["revealed draw bound by open hand instance"],1)

    def test_draw_and_open_slot_must_supply_the_same_proof(self):
        for issue in ("concealed","wrong draw","other draw","other owner","intervening","earlier name",
                      "prior disclosure","reserved","missed","two open","closed","unknown","reordered",
                      "stale slot","named draw","unresolved","conflict","different interval",
                      "reserved draw","reserved prior","other pending","prior lock","empty slot"):
            with self.subTest(issue=issue):
                self.setUp()
                names = self.mixed_visible_draw()
                s,want = self.s,[3,5,7]
                if issue == "concealed":s.want[0][3] ^= 1 << 14
                if issue == "wrong draw":s.uids[0] = 3
                if issue == "other draw":s.want[0][1] = 11<<16
                if issue == "other owner":s.want[0][2] ^= 1
                if issue == "intervening":s.want[1][0] = "DeckShuffle"
                if issue == "earlier name":s.book.name[1] = 77
                if issue == "prior disclosure":s.shown[3] = 77
                if issue == "reserved":s.held.add(7)
                if issue == "reserved draw":s.stay[7] = 3
                if issue == "reserved prior":s.stay[3] = 4
                if issue == "other pending":s.public.activating = dict(uid=13)
                if issue == "prior lock":s.public.locked = [dict(uid=7)]
                if issue == "empty slot":
                    s.uid = lambda p,z,i:[0,7,3][i]
                    blank = [3,0,7]
                    s.hand_disclosures(0,1,[0,7,3],blank)
                    self.assertEqual(blank,[3,0,7])
                if issue == "missed":s.excluded[2,3] = {77}
                if issue == "two open":s.e.side_effect = lambda op,p,k: int(k!=2)
                if issue == "closed":s.e.side_effect = lambda *args:0
                if issue == "unknown":s.asked[0]["said"][0]["facts"]["hand"] = [[0,0]]
                if issue == "reordered":s.book.about[0] = 2
                if issue == "stale slot":s.uid = lambda *args:3
                if issue == "named draw":names[7] = 42
                if issue == "unresolved":s.public.resolving = 2
                if issue == "conflict":s.asked[0]["said"][0]["facts"]["chain"] = [{}]
                if issue == "different interval":s.asked[0]["end"] += 1
                s.hand_disclosures(0,1,[5,7,3],want)
                self.assertEqual(want,[3,5,7])
                self.assertEqual(s.book.swaps,0)
                s.name.assert_not_called()

    def test_a_draw_revealed_after_shuffling_binds_the_new_copy_once(self):
        hand,_ = self.shuffled_draw()
        s = self.s
        s.align_shown_draw()
        self.assertEqual(hand,[3,7,5])
        self.assertEqual(s.owner(s.book.of[s.book.about[2]]),7)
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.align_shown_draw()
        self.assertEqual(s.stats["drawn copy bound by public reveal"],1)
        self.assertFalse(s.book.crossed)
        s.name.assert_not_called()

    def test_the_physical_draw_slot_alone_does_not_confirm_a_reveal(self):
        hand,_ = self.shuffled_draw()
        s = self.s
        hand[:] = [3,7,5]
        self.assertIsNone(s.shown_draw_slot())
        hand[:] = [3,5,7]
        s.align_shown_draw()
        self.assertEqual(hand,[3,7,5])
        self.assertIsNotNone(s.shown_draw_slot())
        s.book.excluded[s.book.about[2]] = {s.book.about[0]}
        self.assertIsNone(s.shown_draw_slot())
        s.book.excluded.clear()
        s.book.about[2] = 0
        self.assertIsNone(s.shown_draw_slot())

    def test_an_incomplete_or_contradictory_draw_cannot_swap_copies(self):
        s = self.s
        for reason in ("older","source","seat","private","name","occurrence","phase","truncated",
                       "unrelated","repeated","other","conflict","open","prior","owner","link"):
            with self.subTest(reason=reason):
                hand, facts = self.shuffled_draw()
                if reason=="older": s.waiting = ("RunDialog",3,1,5,1)
                if reason=="source": s.want[0][2] ^= 1
                if reason=="seat": s.waiting = ("RunDialog",3,1,7,0)
                if reason=="private": facts["hand"] = []
                if reason=="name": s.want[2][2] = 78
                if reason=="occurrence": facts["happened"][0]["turn"] = 6
                if reason=="phase": s.asked[0]["said"][0]["frame"]["board"]["phase"] = 1
                if reason=="truncated": s.asked[0]["end"] = 2
                if reason=="unrelated": s.e.dialog.return_value = dict(mix=[[1,371],[5,77],[5,78]])
                if reason=="repeated": hand[0] = 5
                if reason=="other": s.card = {3:19,5:88,7:77}.get
                if reason=="conflict": s.book.excluded[s.book.about[2]] = {s.book.about[0]}
                if reason=="open": s.e.side_effect = lambda fn,*args: 7 if fn=="DuelGetTurnNum" else int(fn!="DuelGetCurrentPhase")
                if reason=="prior":
                    s.next = 1
                    s.asked.insert(0,dict(end=1))
                if reason=="owner": s.here[2] = 3
                if reason=="link": facts["chain"] = [dict(number=1)]
                before = hand[:],s.book.of[:]
                s.align_shown_draw()
                self.assertEqual((hand,s.book.of),before)
                self.assertFalse(s.book.crossed)

    def test_a_face_down_summon_requires_the_same_public_flip_and_confirmation(self):
        dest = 3 << 1 | 1 << 15
        rows = [["CardMove", 3 << 16, 31, dest, 0], ["RunSpSummon", dest, 0, 1, 0],
                ["CardFlipTurn", dest | 1 << 14, 1, 4, 12], ["CardLockon", 0, 3, 2, 12]]
        self.s.asked = [dict(end=3), dict(end=4)]
        self.assertIsNone(self.s.blind_exit(rows))
        self.s.asked = [dict(end=4)]
        self.assertEqual(self.s.blind_exit(rows), 12)
        self.assertIsNone(self.s.blind_exit(rows[:3]))
        for i, j in ((1, 1), (2, 1), (2, 4), (3, 1), (3, 2), (3, 4)):
            with self.subTest(i=i, j=j):
                copy = [r[:] for r in rows]
                copy[i][j] ^= 1
                self.assertIsNone(self.s.blind_exit(copy))

    def test_a_placement_can_only_refer_to_the_owners_published_group(self):
        s = self.s
        s.cursor = 2
        s.want = [["CardLockon", 0, DECK, 2, 77], ["CardLockon", 0, 256 | DECK, 2, 88]]
        placing = dict(card=88, at=None)
        s.asked = [dict(end=2, ask=["WaitInput", 7, 99, -1], said=[dict(facts=dict(placing=placing))])]
        self.assertEqual(s.blind_placement(2), 88)
        placing["card"] = 99
        self.assertIsNone(s.blind_placement(2))
        placing["card"] = 88
        s.want[0][1] = 1
        self.assertIsNone(s.blind_placement(2))

    def test_recomputing_one_deck_exit_does_not_accumulate_duplicate_reservations(self):
        s = self.s
        s.held,s.released,s.shown,s.told = set(),{},{},set()
        s.reserve(5,7)
        s.reserve(5,9)
        self.assertEqual(s.held,{9})
        s.reserve(2,9)
        s.reserve(5,11)
        self.assertEqual(s.held,{9,11})
        self.assertEqual(s.held_by_row,{2:9,5:11})
        s.release(9,3)
        self.assertEqual(s.held,{11})
        self.assertEqual(s.held_by_row,{5:11})

    def test_short_stock_recalculation_cannot_steal_a_later_exit(self):
        s = self.s
        s.held,s.widened = set(),set()
        s.public.shown[EXTRA] = ({},{})
        s.reserved_order = set
        s.book = SimpleNamespace(of=[0,1,2],about=[1,0,2],label=lambda w:91,must=lambda w:None)
        s.card = lambda uid:91
        pile = [11,9]
        s.pile = lambda p,z:pile
        s.want = [["CardMove",11<<16,31,15,0],["DeckShuffle",1,0,0,0],["CardMove",11<<16,31,17,0]]
        s.stock(3)
        self.assertEqual(s.held_by_row,{0:9,2:11})
        pile.reverse()
        s.stock(1)
        self.assertEqual(s.held_by_row,{0:11,2:9})
        self.assertEqual(s.held,{9,11})
        s.stock(1)
        self.assertEqual(s.held_by_row,{0:11,2:9})

    def test_the_revealed_set_uses_the_latest_reservation_for_that_row(self):
        s = self.s
        s.cursor,s.next,s.stack,s.say = 2,0,[],None
        s.want = [["ChainRun",257,16,1,90],["ChainStep",257,16,0,90],
                  ["CardMove",11<<16,31,15,0],["CardSet",1,7,0,0],["CardFlipTurn",16399,1,4,91],
                  ["CardLockon",1,7,2,91],["CardFlipTurn",15,0,4,0],
                  ["DeckShuffle",1,0,0,0],["ChainEnd",257,16,1,90]]
        s.asked = [dict(end=len(s.want))]
        s.book = SimpleNamespace(card=lambda n:(91,3))
        s.uids,s.held,s.whose = [7,0],set(),lambda n:0
        s.free = lambda u:False
        s.card = {7:90,9:91,11:91}.get
        s.public.said = dict(text=54,mix=[])
        s.public.resolving,s.public.activating = 1,None
        s.public.chain = [dict(number=1,state=1,uid=7,player=1,zone=16,card=90)]
        s.pile = lambda p,z:[9,11] if z==DECK else []
        s.e.side_effect = lambda op,*args:2 if args==(1,DECK) else 0
        s.e.list.return_value = dict(min=1,max=1,multi=False)
        s.items = lambda:[[91,9,DECK,0,2052,0],[91,11,DECK,0,2052,0]]
        s.waiting = ("RunList",1,6,0,1)
        s.reserved_order = set
        s.reserve(2,9)
        s.reserve(2,11)
        s.reserve(1,9)
        self.assertEqual(s.ways(),[[("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]])
        # Neither a later action in another slot nor an equally named
        # card in the original menu supplies the destination.
        s.want.append(["CardMove",4<<16,27,16407,91])
        s.asked[0]["end"] += 1
        s.e.slots.return_value = [(1,11,0),(1,7,0)]
        s.e.side_effect = lambda op,*args:4096 if op=="DuelComGetCommandMask" else (2 if args==(1,DECK) else 0)
        s.waiting = ("WaitInput",7,11,-1,1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,7,0,12)]])
        s.waiting = ("WaitInput",7,9,-1,1)
        self.assertEqual(s.ways(),[])
        s.e.slots.return_value = [(1,11,0)]
        s.waiting = ("WaitInput",7,11,-1,1)
        self.assertEqual(s.ways(),[])
        original = s.e.side_effect
        s.e.side_effect = lambda op,*args:1 if op=="DuelGetCardNum" and args==(1,7) else original(op,*args)
        self.assertIs(s.reserved_set(),False)
        self.assertEqual(s.ways(),[])
        s.waiting = ("RunList",1,6,0,1)
        self.assertEqual(s.ways(),[])
        s.e.side_effect = original
        s.want.pop()
        s.asked[0]["end"] -= 1
        for i,k in ((0,3),(2,1),(2,2),(2,3),(3,2),(4,4),(5,2),(6,1),(7,1),(8,3)):
            s.want[i][k] ^= 1
            self.assertIsNone(s.reserved_set(),(i,k))
            s.want[i][k] ^= 1
        s.items = lambda:[[91,9,DECK,0,2052,0]]
        self.assertEqual(s.ways(),[])
        s.reserved_order = lambda:{9}
        self.assertIsNone(s.reserved_set())
        s.reserved_order = set
        s.asked[0]["end"] -= 1
        self.assertIsNone(s.reserved_set())

    def test_deck_selection_and_destination_use_the_same_public_move(self):
        s = self.s
        s.cursor,s.next,s.stack,s.say = 2,0,[],None
        s.free = lambda u:False
        s.want = [["ChainRun",257,3,1,90],["ChainStep",257,3,0,90],
                  ["CardMove",13<<16,31,16407,91],["DeckShuffle",1,0,0,0],["ChainEnd",257,3,1,90]]
        s.asked = [dict(end=5)]
        s.uids,s.held = [7,0,0,0,0],{9}
        s.whose = lambda n:0
        s.card = {7:90,9:91,11:92}.get
        s.public.said = dict(text=450,mix=[])
        s.public.resolving = 1
        s.public.chain = [dict(number=1,state=1,uid=7,player=1,zone=3,card=90)]
        pile = [9,11]
        s.pile = lambda p,z:pile
        s.e.side_effect = lambda op,*args:4096 if op=="DuelComGetCommandMask" else (len(pile) if args==(1,DECK) else 0)
        s.e.slots.return_value = [(1,7,0),(1,11,0)]
        s.waiting = ("WaitInput",7,9,-1,1)
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,11,0,12)]])
        s.e.list.return_value = dict(min=1,max=1,multi=False)
        s.items = lambda:[[92,11,DECK,0,2052,0],[91,9,DECK,0,2052,0]]
        s.waiting = ("RunList",1,6,0,1)
        self.assertEqual(s.ways(),[[("DuelListSetCardExData",1,1),("DuelListSetIndex",1)]])
        for bad in ((92,9,DECK),(91,9,HAND),(91,9,DECK)):
            s.items = lambda:[[*bad,0,2052,0],[91,9,DECK,0,2052,0]]
            self.assertEqual(s.ways(),[])
        for obj,k,change in ((s.want[2],2,30),(s.want[2],3,23),(s.want[2],4,93),
                             (s.want[3],1,0),(s.want[4],3,2),(s.uids,0,5),(s.asked[0],"end",4)):
            old = obj[k]
            obj[k] = change
            self.assertIsNone(s.deck_placement())
            obj[k] = old
        s.card = {7:90,9:91,11:91}.get
        self.assertIsNone(s.deck_placement())
        pile.pop()
        s.held.clear()
        self.assertIsNone(s.deck_placement())

    def test_direct_deck_activation_uses_the_same_link_menu_and_field_card(self):
        s = self.s
        s.cursor,s.next,s.stack,s.say = 2,0,[],None
        s.want = [["ChainRun",257,3,1,90],["ChainStep",257,3,0,90],
                  ["CardMove",0,31,16407,91],["CardHappen",16407,91,0,91],
                  ["DeckShuffle",1,0,0,0],["ChainEnd",257,3,1,90]]
        counts = [[0]*18 for _ in range(2)]
        counts[1][11] = 1
        visible = dict(player=1,locate=11,index=0,card_id=91,face_up=True)
        counts[1][DECK] = 1
        board = dict(my_player=0,cards=[visible],counts=counts)
        ask = ["RunDialog",4,1,0]
        packet = dict(facts=dict(ask=ask,log_at=0,log=s.want,chain=[],resolving=None),frame=dict(board=board))
        s.asked = [dict(end=6,ask=ask,said=[packet])]
        s.uids,s.held = [7,0,0,0,0,0],{9}
        s.whose = lambda n:0
        s.card = {7:90,9:91,11:92}.get
        s.public.said = dict(text=246,mix=[])
        s.public.resolving = 1
        s.public.chain = [dict(number=1,state=1,uid=7,player=1,zone=3,card=90,targets=[])]
        pile = [9,11]
        s.pile = lambda p,z:pile
        occupied = [0]
        s.e.side_effect = lambda op,*args:len(pile) if args==(1,DECK) else occupied[0]
        s.e.dialog.return_value = dict(mix=[[1,191],[5,91]])
        s.waiting = s.e.waiting = ("RunDialog",3,1,7,1)
        s.held_by_row = {2:9}
        chosen = [("DuelListSetCardExData",0,1),("DuelListSetIndex",0)]
        s.stack = [SimpleNamespace(why="RunList 1 6",cursor=2,next=0,n=1,ways=[chosen],
                                   waiting=("RunList",1,6,0,1),offer=[9,11])]
        self.assertTrue(s.deck_activation(7))
        self.assertEqual(s.ways(),[[("DuelDlgSetResult",1)]])
        s.held = {9,11}
        s.held_by_row = {2:11,7:9}
        self.assertFalse(s.deck_activation(7))
        s.held_by_row = {2:9}
        for obj,k,bad in ((s.want[2],2,30),(s.want[2],3,23),(s.want[3],2,92),(s.want[4],1,0),
                          (s.want[5],3,2),(s.uids,0,5),(s.asked[0],"end",5),(occupied,0,1),
                          (board,"my_player",1),(visible,"face_up",False),(visible,"card_id",92),
                          (counts[1],DECK,0),(packet["facts"],"chain",s.public.chain),
                          (packet["facts"],"resolving",1),(chosen,1,("DuelListSetIndex",1)),
                          (s.stack[0].offer,0,11),(s.e.dialog.return_value,"mix",[[1,191],[5,92]])):
            old = obj[k]
            obj[k] = bad
            self.assertFalse(s.deck_activation(7))
            obj[k] = old
        s.held.clear()
        self.assertFalse(s.deck_activation(7))

    def test_tribute_follows_the_visible_release_and_completed_normal_summon(self):
        s = self.s
        s.public.said,s.public.chain,s.public.activating = dict(text=18,mix=[]),[],None
        s.waiting,s.stack = ("WaitInput",8,31,2,1),[]
        s.want = [["CardMove",8<<16,16391,16417,71],["CardMove",2<<16,91,16391,72],
                  ["RunSummon",16391,0,0,72],["CutinSuccess",1,0,0,72]]
        s.asked = [dict(end=4)]
        s.e.slots.return_value = [(1,2,0),(1,3,0)]
        s.e.side_effect = lambda op,p,z,*a:4096 if op=="DuelComGetCommandMask" else (2 if z==HAND else int(z!=GRAVE))
        s.whose = lambda n:[3,5,5,5][n]
        s.uid = lambda p,z,i:{(1,3,0):3,(1,HAND,1):5}.get((p,z,i),0)
        s.card = {3:71,5:72}.get
        self.assertEqual(s.ways(),[[("DuelComDoCommand",1,3,0,12)]])
        for obj,k,change in ((s.want[0],2,7),(s.want[0],3,16481),(s.want[1],2,27),(s.want[1],2,155),
                             (s.want[2],4,71),(s.want[3],0,"ChainSet"),(s.asked[0],"end",2)):
            old = obj[k]
            obj[k] = change
            self.assertIsNone(s.single_tribute([(1,3,0)]))
            obj[k] = old
        s.uid = lambda p,z,i:{(1,3,0):2,(1,HAND,1):5}.get((p,z,i),0)
        s.whose = lambda n:[2,5,5,5][n]
        s.card = {2:71,5:72}.get
        self.assertIsNone(s.single_tribute([(1,3,0)]))

    def test_future_moves_cannot_override_the_observed_placement(self):
        s = self.s
        s.cursor, s.waiting = 2, ("RunList", 1, 138, 0, 1)
        s.want = [["CardLockon", 0, DECK, 2, 77], ["CardLockon", 0, 256 | DECK, 2, 88]]
        placing = dict(card=88, at=None)
        s.asked = [dict(end=2, ask=["WaitInput", 7, 99, -1], said=[dict(facts=dict(placing=placing))])]
        s.e = SimpleNamespace(work=bytearray(LOW), list=lambda: dict(min=1, max=1, multi=False))
        struct.pack_into("<IIH2H", s.e.work, pending.OPERATION, pending.BLIND_GROUP, 2, 99, 18, 4)
        s.public.shown[DECK][0].update({18: 0, 4: 1})
        s.card = {18: 77, 4: 88}.__getitem__
        s.items = lambda: [[0, 0, DECK, 0, 0, 0]] * 2
        s.whose = lambda _: 0
        expected = [[("DuelDlgSetResult", 1), ("DuelListSetIndex", 1)]]
        self.assertEqual(s.ways(), expected)
        s.want.append(["CardMove", 0, DECK << 1, HAND << 1, 77])
        self.assertEqual(s.ways(), expected)
        placing["card"] = 0
        self.assertEqual(s.ways(), [])

    def test_a_discarded_summon_uses_the_original_hand_slot(self):
        s = self.s
        s.want = [["CardMove", 10 << 16, self.hand-64, self.grave, 12],
                  ["CardMove", 10 << 16, self.hand, self.grave+64, 11],
                  ["CardMove", 3 << 16, self.grave+64, 1 | 1 << 14, 11]]
        s.asked = [dict(end=2), dict(end=3)]
        self.assertIsNone(s.discarded_source(s.want, (1, GRAVE, 3), 11, 2))
        s.asked = [dict(end=3)]
        s.e.side_effect = lambda api, p, z, *args: 2 if api == "DuelGetCardNum" else (4 if z == HAND else 0)
        self.assertEqual(s.deed(True), ((1, HAND, 3), (2,), 11, 2))
        for change in ("different copy", "gap", "effect moved it", "already in grave"):
            with self.subTest(change=change):
                rows = [r[:] for r in s.want]
                if change == "different copy":
                    rows[1][4] += 1
                if change == "gap":
                    rows[0][3] += 64
                if change == "effect moved it":
                    rows[1][1] = 0
                index = 1 if change == "already in grave" else 3
                self.assertIsNone(s.discarded_source(rows, (1, GRAVE, index), 11, 2))
        for hand_mask in (0, 4):
            with self.subTest(hand_mask=hand_mask):
                s.e.side_effect = lambda api, p, z, *args: 2 if api == "DuelGetCardNum" else (hand_mask if z == HAND else 4)
                self.assertIsNone(s.discarded_source(s.want, (1, GRAVE, 3), 11, 2))
